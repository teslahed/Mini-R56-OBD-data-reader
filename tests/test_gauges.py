from pathlib import Path

from obd_reader.gauges import START_ANGLE, SWEEP, best_columns, ease_towards, fraction, needle_angle
from obd_reader.variables import Variable, load_variables, save_variables


def test_best_columns_uses_more_columns_for_wide_windows_and_fewer_for_tall_ones():
    assert best_columns(8, 1051, 550) == 4
    assert best_columns(8, 1051, 1000) == 3
    assert best_columns(8, 600, 1400) == 2


def test_best_columns_handles_single_gauge_and_zero_size():
    assert best_columns(1, 800, 600) == 1
    assert best_columns(5, 0, 0) == 1


def test_needle_sweeps_from_start_to_end_of_scale():
    assert needle_angle(0, 0, 6000) == START_ANGLE
    assert needle_angle(6000, 0, 6000) == START_ANGLE - SWEEP
    assert needle_angle(3000, 0, 6000) == START_ANGLE - SWEEP / 2


def test_fraction_clamps_out_of_range_values():
    assert fraction(-10, 0, 100) == 0.0
    assert fraction(150, 0, 100) == 1.0
    assert fraction(5, 10, 10) == 0.0


def test_ease_towards_converges_exactly_on_target():
    value = 0.0
    for _ in range(200):
        value = ease_towards(value, 800.0, 0.0, 6000.0)
    assert value == 800.0


def test_gauge_range_round_trips_through_csv(tmp_path: Path):
    path = tmp_path / "variables.csv"
    save_variables([
        Variable(address=0x009E, name="Eng_nAvrg", scale=0.125, gauge_min=0, gauge_max=6000, poll=True),
        Variable(address=0x1234, length=2),
    ], path)
    loaded = {v.address: v for v in load_variables(path)}
    assert loaded[0x009E].gauge_min == 0 and loaded[0x009E].gauge_max == 6000
    assert loaded[0x1234].gauge_min is None and loaded[0x1234].gauge_max is None
