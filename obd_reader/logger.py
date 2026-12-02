"""Human-readable CSV logger: one file per session, one row per poll cycle."""

import csv
from datetime import datetime
from pathlib import Path
from typing import IO, Sequence

from .variables import Variable

TIME_HEADERS = ["Time", "Elapsed [s]"]


class CsvLogger:
    def __init__(self, directory: Path, variables: Sequence[Variable]) -> None:
        self.directory = directory
        self.variables = list(variables)
        self.path: Path | None = None
        self._fh: IO[str] | None = None
        self._writer = None
        self._started_at: datetime | None = None

    def start(self, when: datetime | None = None) -> Path:
        if self._fh is not None:
            raise RuntimeError("logger already running")
        self.directory.mkdir(parents=True, exist_ok=True)
        self._started_at = when or datetime.now()
        stamp = self._started_at.strftime("%Y%m%d_%H%M%S")
        self.path = self.directory / f"obd_session_{stamp}.csv"
        self._fh = self.path.open("w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._fh)
        self._writer.writerow(TIME_HEADERS + [v.column_label() for v in self.variables])
        self._fh.flush()
        return self.path

    def write_cycle(self, latest: dict[int, bytes], when: datetime) -> None:
        if self._writer is None or self._started_at is None:
            raise RuntimeError("logger not started")
        elapsed = (when - self._started_at).total_seconds()
        row = [when.isoformat(timespec="milliseconds"), f"{elapsed:.1f}"]
        for var in self.variables:
            raw = latest.get(var.address)
            row.append("" if raw is None else var.format_value(raw))
        self._writer.writerow(row)
        self._fh.flush()

    def stop(self) -> None:
        if self._fh is not None:
            self._fh.close()
        self._fh = None
        self._writer = None
        self._started_at = None
