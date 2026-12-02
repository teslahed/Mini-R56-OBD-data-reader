"""Load saved CSV session logs and step through them at a variable speed."""

import bisect
import csv
import re
from dataclasses import dataclass
from pathlib import Path

ELAPSED_HEADER = "Elapsed [s]"
ADDRESS_PATTERN = re.compile(r"0x([0-9A-Fa-f]{4})")
FIRST_VALUE_COLUMN = 2


@dataclass(frozen=True)
class Recording:
    columns: dict[int, int]
    times: list[float]
    rows: list[list[str]]

    @property
    def duration(self) -> float:
        return self.times[-1]


def load_recording(path: Path) -> Recording:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header or len(header) <= FIRST_VALUE_COLUMN or header[1] != ELAPSED_HEADER:
            raise ValueError("Not an OBD session log (missing Elapsed column).")
        columns: dict[int, int] = {}
        for index, title in enumerate(header[FIRST_VALUE_COLUMN:], start=FIRST_VALUE_COLUMN):
            matches = ADDRESS_PATTERN.findall(title)
            if not matches:
                raise ValueError(f"Column has no DDE address: {title}")
            columns[int(matches[-1], 16)] = index
        times: list[float] = []
        rows: list[list[str]] = []
        for record in reader:
            if not record:
                continue
            if len(record) != len(header):
                raise ValueError(f"Row {len(rows) + 2} has {len(record)} fields, expected {len(header)}.")
            times.append(float(record[1]))
            rows.append(record)
    if not rows:
        raise ValueError("Log contains no data rows.")
    return Recording(columns=columns, times=times, rows=rows)


class Playback:
    def __init__(self, recording: Recording, speed: float = 1.0) -> None:
        self.recording = recording
        self.speed = speed
        self.position = 0.0
        self.playing = False

    def advance(self, wall_seconds: float) -> None:
        if not self.playing:
            return
        self.position = min(self.recording.duration, self.position + wall_seconds * self.speed)
        if self.position >= self.recording.duration:
            self.playing = False

    def toggle(self) -> None:
        if self.playing:
            self.playing = False
            return
        if self.position >= self.recording.duration:
            self.position = 0.0
        self.playing = True

    def row_index(self) -> int:
        return max(0, bisect.bisect_right(self.recording.times, self.position) - 1)

    def text(self, address: int) -> str | None:
        column = self.recording.columns.get(address)
        if column is None:
            return None
        return self.recording.rows[self.row_index()][column]

    def numeric(self, address: int) -> float | None:
        try:
            return float(self.text(address))
        except (TypeError, ValueError):
            return None
