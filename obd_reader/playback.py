"""Load saved CSV session logs and step through them at a variable speed."""

import bisect
import csv
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from .series import Series
from .session_notes import SessionNote, parse_notes, split_notes

ELAPSED_HEADER = "Elapsed [s]"
ADDRESS_PATTERN = re.compile(r"0x([0-9A-Fa-f]{4})")
FIRST_VALUE_COLUMN = 2


@dataclass(frozen=True)
class Recording:
    columns: dict[int, int]
    times: list[float]
    rows: list[list[str]]
    notes: tuple[SessionNote, ...] = ()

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
        data_rows, note_rows = split_notes(list(reader))
    times: list[float] = []
    rows: list[list[str]] = []
    for record in data_rows:
        if not record:
            continue
        if len(record) != len(header):
            raise ValueError(f"Row {len(rows) + 2} has {len(record)} fields, expected {len(header)}.")
        times.append(float(record[1]))
        rows.append(record)
    if not rows:
        raise ValueError("Log contains no data rows.")
    return Recording(columns=columns, times=times, rows=rows, notes=tuple(parse_notes(note_rows)))


class Playback:
    def __init__(self, recording: Recording, speed: float = 1.0, loop: bool = False) -> None:
        self.recording = recording
        self.speed = speed
        self.loop = loop
        self.position = 0.0
        self.playing = False
        self.range_start: float | None = None
        self.range_end: float | None = None
        self._series: dict[int, Series] = {}

    def loop_bounds(self) -> tuple[float, float]:
        start = 0.0 if self.range_start is None else self.range_start
        end = self.recording.duration if self.range_end is None else self.range_end
        return (start, end) if start <= end else (end, start)

    def set_a(self) -> None:
        self.range_start = self.position

    def set_b(self) -> None:
        self.range_end = self.position

    def clear_range(self) -> None:
        self.range_start = None
        self.range_end = None

    def advance(self, wall_seconds: float) -> None:
        if not self.playing:
            return
        start, end = self.loop_bounds()
        position = self.position + wall_seconds * self.speed
        if position < end:
            self.position = position
        elif self.loop and end > start:
            self.position = start + (position - start) % (end - start)
        else:
            self.position = max(self.position, end)
            self.playing = False

    def toggle(self) -> None:
        if self.playing:
            self.playing = False
            return
        start, end = self.loop_bounds()
        if self.position >= end:
            self.position = start
        self.playing = True

    def seek(self, position: float) -> None:
        self.position = min(self.recording.duration, max(0.0, position))

    def crossings(self, address: int, threshold: float) -> list[float]:
        column = self.recording.columns.get(address)
        if column is None:
            return []
        times: list[float] = []
        above: bool | None = None
        for time, row in zip(self.recording.times, self.recording.rows):
            try:
                value = float(row[column])
            except ValueError:
                continue
            is_above = value > threshold
            if above is not None and is_above != above:
                times.append(time)
            above = is_above
        return times

    def jump_to_crossing(self, address: int, threshold: float, forward: bool) -> bool:
        times = self.crossings(address, threshold)
        if forward:
            target = next((t for t in times if t > self.position), None)
        else:
            target = next((t for t in reversed(times) if t < self.position), None)
        if target is None:
            return False
        self.seek(target)
        return True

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

    @cached_property
    def varying(self) -> frozenset[int]:
        return frozenset(
            address for address, column in self.recording.columns.items()
            if len({row[column] for row in self.recording.rows if row[column]}) > 1
        )

    def series(self, address: int) -> Series | None:
        if address not in self._series:
            column = self.recording.columns.get(address)
            if column is None:
                return None
            samples = Series(max_samples=len(self.recording.rows))
            for time, row in zip(self.recording.times, self.recording.rows):
                try:
                    samples.append(time, float(row[column]))
                except ValueError:
                    continue
            self._series[address] = samples
        return self._series[address]
