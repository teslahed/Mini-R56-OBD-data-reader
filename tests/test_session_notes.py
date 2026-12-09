import csv
from itertools import takewhile
from datetime import datetime
from pathlib import Path

from obd_reader.logger import CsvLogger
from obd_reader.playback import load_recording
from obd_reader.session_notes import add_session_note, read_session_notes
from obd_reader.variables import Variable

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


def test_wizard_style_log_keeps_cycles_and_step_notes_after_stop(tmp_path: Path):
    var = Variable(address=0x009E, name="Eng_nAvrg", unit="rpm", scale=0.25, decimals=1, poll=True)
    logger = CsvLogger(tmp_path, [var])
    path = logger.start(datetime(2026, 12, 3, 9, 0, 0))
    logger.write_cycle({0x009E: bytes([0x0D, 0x40])}, datetime(2026, 12, 3, 9, 0, 1))
    logger.add_note("Stationary step 1 (KOEO): PASS - ok", datetime(2026, 12, 3, 9, 0, 2))
    logger.write_cycle({0x009E: bytes([0x0D, 0x40])}, datetime(2026, 12, 3, 9, 0, 3))
    logger.stop()

    notes = read_session_notes(path)
    assert [n.text for n in notes] == ["Stationary step 1 (KOEO): PASS - ok"]
    assert len(load_recording_rows(path)) == 2


def load_recording_rows(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))[1:]
    return [row for row in takewhile(bool, rows)]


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
