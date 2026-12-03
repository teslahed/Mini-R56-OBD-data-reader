"""Notes stored at the end of a session CSV, after a blank row and a "Notes" marker row.

Each note is one row: "Note", saved-at time, text.
"""

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

NOTES_MARKER = "Notes"
NOTE_LABEL = "Note"
NOTE_FIELDS = 3


@dataclass(frozen=True)
class SessionNote:
    saved_at: str
    text: str


def split_notes(rows: list[list[str]]) -> tuple[list[list[str]], list[list[str]]]:
    for index, row in enumerate(rows):
        if row == [NOTES_MARKER]:
            return rows[:index], rows[index + 1:]
    return rows, []


def parse_notes(rows: list[list[str]]) -> list[SessionNote]:
    return [
        SessionNote(saved_at=row[1], text=row[2])
        for row in rows
        if len(row) == NOTE_FIELDS and row[0] == NOTE_LABEL
    ]


def read_session_notes(path: Path) -> list[SessionNote]:
    with path.open(newline="", encoding="utf-8") as fh:
        _data, note_rows = split_notes(list(csv.reader(fh)))
    return parse_notes(note_rows)


def write_session_notes(path: Path, notes: list[SessionNote]) -> None:
    with path.open(newline="", encoding="utf-8") as fh:
        data, _old = split_notes(list(csv.reader(fh)))
    while data and not data[-1]:
        data.pop()
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerows(data)
        if notes:
            writer.writerow([])
            writer.writerow([NOTES_MARKER])
            writer.writerows([NOTE_LABEL, note.saved_at, note.text] for note in notes)


def add_session_note(path: Path, text: str, when: datetime) -> list[SessionNote]:
    notes = read_session_notes(path) + [SessionNote(when.isoformat(timespec="seconds"), text)]
    write_session_notes(path, notes)
    return notes
