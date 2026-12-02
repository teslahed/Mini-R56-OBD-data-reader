import pytest

from obd_reader.playback import Playback, load_recording


LOG = (
    "Time,Elapsed [s],Engine speed (0x1234),Coolant (0x0042)\n"
    "12:00:00,0.0,800,40\n"
    "12:00:01,1.0,1500,\n"
    "12:00:03,3.0,2000,55\n"
)


def write_log(tmp_path, text=LOG):
    path = tmp_path / "session.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_recording_maps_addresses_to_columns(tmp_path):
    rec = load_recording(write_log(tmp_path))
    assert rec.columns == {0x1234: 2, 0x0042: 3}
    assert rec.times == [0.0, 1.0, 3.0]
    assert rec.duration == 3.0


def test_load_recording_rejects_non_session_file(tmp_path):
    with pytest.raises(ValueError, match="Not an OBD session log"):
        load_recording(write_log(tmp_path, "a,b,c\n1,2,3\n"))


def test_load_recording_rejects_column_without_address(tmp_path):
    text = "Time,Elapsed [s],Engine speed\n12:00:00,0.0,800\n"
    with pytest.raises(ValueError, match="no DDE address"):
        load_recording(write_log(tmp_path, text))


def test_load_recording_rejects_ragged_row(tmp_path):
    text = "Time,Elapsed [s],Engine speed (0x1234)\n12:00:00,0.0\n"
    with pytest.raises(ValueError, match="fields"):
        load_recording(write_log(tmp_path, text))


def test_load_recording_rejects_empty_log(tmp_path):
    header = "Time,Elapsed [s],Engine speed (0x1234)\n"
    with pytest.raises(ValueError, match="no data rows"):
        load_recording(write_log(tmp_path, header))


def test_playback_starts_paused_at_first_row(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    assert not pb.playing
    assert pb.position == 0.0
    assert pb.text(0x1234) == "800"
    assert pb.numeric(0x1234) == 800.0


def test_advance_does_nothing_while_paused(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    pb.advance(5.0)
    assert pb.position == 0.0


def test_speed_scales_how_fast_position_moves(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)), speed=4.0)
    pb.toggle()
    pb.advance(0.5)
    assert pb.position == pytest.approx(2.0)
    assert pb.row_index() == 1
    assert pb.numeric(0x1234) == 1500.0


def test_playback_stops_at_end_and_clamps_position(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    pb.toggle()
    pb.advance(100.0)
    assert pb.position == 3.0
    assert not pb.playing
    assert pb.row_index() == 2
    assert pb.numeric(0x1234) == 2000.0


def test_toggle_restarts_from_beginning_after_end(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    pb.toggle()
    pb.advance(100.0)
    pb.toggle()
    assert pb.playing
    assert pb.position == 0.0


def test_empty_cell_reads_as_no_numeric_value(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    pb.position = 1.5
    assert pb.text(0x0042) == ""
    assert pb.numeric(0x0042) is None


def test_unknown_address_returns_none(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    assert pb.text(0xBEEF) is None
    assert pb.numeric(0xBEEF) is None
