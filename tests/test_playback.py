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


def test_varying_lists_only_columns_with_changing_values(tmp_path):
    text = (
        "Time,Elapsed [s],Engine speed (0x1234),Gear (0x0042)\n"
        "12:00:00,0.0,800,3\n"
        "12:00:01,1.0,1500,3\n"
    )
    playback = Playback(load_recording(write_log(tmp_path, text)))
    assert playback.varying == {0x1234}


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


def test_seek_clamps_to_recording_bounds(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    pb.seek(-5.0)
    assert pb.position == 0.0
    pb.seek(100.0)
    assert pb.position == 3.0
    pb.seek(1.5)
    assert pb.row_index() == 1


def test_crossings_report_times_where_value_changes_side(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    assert pb.crossings(0x1234, 1000) == [1.0]
    assert pb.crossings(0x1234, 1600) == [3.0]
    assert pb.crossings(0x1234, 500) == []


def test_crossings_skip_empty_cells(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    assert pb.crossings(0x0042, 50) == [3.0]


def test_crossings_unknown_address_is_empty(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    assert pb.crossings(0xBEEF, 0) == []


def test_jump_to_crossing_moves_forward_then_back(tmp_path):
    pb = Playback(load_recording(write_log(tmp_path)))
    assert pb.jump_to_crossing(0x1234, 1000, forward=True)
    assert pb.position == 1.0
    assert not pb.jump_to_crossing(0x1234, 1000, forward=True)
    assert pb.position == 1.0
    pb.seek(3.0)
    assert pb.jump_to_crossing(0x1234, 1000, forward=False)
    assert pb.position == 1.0
    assert not pb.jump_to_crossing(0x1234, 1000, forward=False)


def make_playback(tmp_path, loop=False):
    return Playback(load_recording(write_log(tmp_path)), loop=loop)


def test_loop_wraps_back_to_start_at_end(tmp_path):
    pb = make_playback(tmp_path, loop=True)
    pb.toggle()
    pb.advance(2.5)
    pb.advance(1.0)
    assert pb.playing
    assert pb.position == pytest.approx(0.5)


def test_loop_range_repeats_between_a_and_b(tmp_path):
    pb = make_playback(tmp_path, loop=True)
    pb.seek(1.0)
    pb.set_a()
    pb.seek(2.0)
    pb.set_b()
    pb.seek(0.0)
    pb.toggle()
    pb.advance(2.5)
    assert pb.playing
    assert pb.position == pytest.approx(1.5)


def test_without_loop_playback_stops_at_b(tmp_path):
    pb = make_playback(tmp_path)
    pb.seek(2.0)
    pb.set_b()
    pb.seek(0.0)
    pb.toggle()
    pb.advance(5.0)
    assert not pb.playing
    assert pb.position == pytest.approx(2.0)


def test_stop_at_b_never_moves_position_backwards(tmp_path):
    pb = make_playback(tmp_path)
    pb.seek(2.0)
    pb.set_b()
    pb.seek(0.0)
    pb.toggle()
    pb.advance(2.5)
    pb.seek(2.8)
    pb.playing = True
    pb.advance(0.1)
    assert not pb.playing
    assert pb.position == pytest.approx(2.8)


def test_play_past_b_restarts_at_a(tmp_path):
    pb = make_playback(tmp_path)
    pb.seek(1.0)
    pb.set_a()
    pb.seek(2.0)
    pb.set_b()
    pb.toggle()
    assert pb.playing
    assert pb.position == pytest.approx(1.0)


def test_reversed_markers_are_treated_as_a_range(tmp_path):
    pb = make_playback(tmp_path)
    pb.seek(2.0)
    pb.set_a()
    pb.seek(1.0)
    pb.set_b()
    assert pb.loop_bounds() == (1.0, 2.0)


def test_clear_range_restores_whole_recording(tmp_path):
    pb = make_playback(tmp_path)
    pb.seek(1.0)
    pb.set_a()
    pb.seek(2.0)
    pb.set_b()
    pb.clear_range()
    assert pb.loop_bounds() == (0.0, 3.0)
