from datetime import datetime
from pathlib import Path

from obd_reader.playback import load_recording
from obd_reader.session_notes import add_session_note, read_session_notes

HEADER = "Time,Elapsed [s],Eng speed [rpm] (0x009E)"


def write_session(path: Path, rows: int = 3) -> Path:
    lines = [HEADER] + [f"12:00:0{i},{i}.0,{800 + i}" for i in range(rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_note_round_trip_keeps_commas_quotes_and_newlines(tmp_path: Path):
    path = write_session(tmp_path / "obd.csv")
    text = 'Idle, "cold start"\nsecond line'
    add_session_note(path, text, datetime(2026, 12, 3, 9, 30, 15))

    notes = read_session_notes(path)

    assert len(notes) == 1
    assert notes[0].saved_at == "2026-12-03T09:30:15"
    assert notes[0].text == text


def test_adding_notes_keeps_data_rows_and_appends_in_order(tmp_path: Path):
    path = write_session(tmp_path / "obd.csv")
    add_session_note(path, "first", datetime(2026, 1, 1, 10, 0, 0))
    add_session_note(path, "second", datetime(2026, 1, 1, 10, 5, 0))

    recording = load_recording(path)

    assert recording.times == [0.0, 1.0, 2.0]
    assert [note.text for note in recording.notes] == ["first", "second"]
    assert [note.saved_at for note in recording.notes] == [
        "2026-01-01T10:00:00",
        "2026-01-01T10:05:00",
    ]


def test_session_without_notes_loads_with_empty_notes(tmp_path: Path):
    path = write_session(tmp_path / "obd.csv")

    recording = load_recording(path)

    assert recording.notes == ()
    assert len(recording.times) == 3
    assert read_session_notes(path) == []


def test_notes_are_written_after_blank_row_and_marker(tmp_path: Path):
    path = write_session(tmp_path / "obd.csv")
    add_session_note(path, "hello", datetime(2026, 1, 1, 10, 0, 0))

    tail = path.read_text(encoding="utf-8").splitlines()[-4:]

    assert tail == ["12:00:02,2.0,802", "", "Notes", "Note,2026-01-01T10:00:00,hello"]
