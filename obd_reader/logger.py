"""Human-readable CSV logger: one file per session, one row per poll cycle."""

import csv
from datetime import datetime
from pathlib import Path
from typing import IO, Sequence

from .session_notes import SessionNote, read_session_notes, write_session_notes
from .variables import Variable

TIME_HEADERS = ["Time", "Elapsed [s]"]
MAX_FILE_BYTES = 10 * 1024 * 1024


def format_elapsed(seconds: float) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


class CsvLogger:
    def __init__(self, directory: Path, variables: Sequence[Variable], max_bytes: int = MAX_FILE_BYTES) -> None:
        self.directory = directory
        self.variables = list(variables)
        self.max_bytes = max_bytes
        self.path: Path | None = None
        self._fh: IO[str] | None = None
        self._writer = None
        self._started_at: datetime | None = None
        self._stamp = ""
        self._part = 1
        self._header: list[str] = []
        self._pending_notes: list[SessionNote] = []

    def start(self, when: datetime | None = None) -> Path:
        if self._fh is not None:
            raise RuntimeError("logger already running")
        self.directory.mkdir(parents=True, exist_ok=True)
        self._started_at = when or datetime.now()
        self._stamp = self._started_at.strftime("%Y%m%d_%H%M%S")
        self._part = 1
        self._header = TIME_HEADERS + [v.column_label() for v in self.variables]
        self.path = self._open_segment()
        return self.path

    def _open_segment(self) -> Path:
        suffix = "" if self._part == 1 else f"_part{self._part}"
        path = self.directory / f"obd_session_{self._stamp}{suffix}.csv"
        self._fh = path.open("w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._fh)
        self._writer.writerow(self._header)
        self._fh.flush()
        return path

    def _rotate(self) -> None:
        self._fh.close()
        self._part += 1
        self.path = self._open_segment()

    def elapsed_seconds(self, now: datetime) -> float | None:
        if self._started_at is None:
            return None
        return (now - self._started_at).total_seconds()

    def write_cycle(self, latest: dict[int, bytes], when: datetime) -> None:
        if self._writer is None or self._started_at is None:
            raise RuntimeError("logger not started")
        row = [when.isoformat(timespec="milliseconds"), f"{self.elapsed_seconds(when):.1f}"]
        for var in self.variables:
            raw = latest.get(var.address)
            row.append("" if raw is None else var.format_value(raw))
        self._writer.writerow(row)
        self._fh.flush()
        if self.path.stat().st_size >= self.max_bytes:
            self._rotate()

    def add_note(self, text: str, when: datetime) -> None:
        if self._started_at is None:
            raise RuntimeError("logger not started")
        self._pending_notes.append(SessionNote(when.isoformat(timespec="seconds"), text))

    def stop(self) -> None:
        if self._fh is not None:
            self._fh.close()
        self._fh = None
        self._writer = None
        self._started_at = None
        if self._pending_notes and self.path is not None:
            write_session_notes(self.path, read_session_notes(self.path) + self._pending_notes)
        self._pending_notes = []
