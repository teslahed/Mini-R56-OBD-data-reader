import json
from pathlib import Path

from obd_reader.settings import Settings, load_settings, save_settings


def test_graph_groups_round_trip(tmp_path: Path):
    path = tmp_path / "settings.json"
    save_settings(Settings(graph_groups=[[0x000C, 0x0004], [0x0005]]), path)
    assert load_settings(path).graph_groups == [[0x000C, 0x0004], [0x0005]]


def test_invalid_graph_groups_are_cleaned_on_load(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"graph_groups": [[1, 1, "x", True, 2], "bad", [], [2, 3]]}))
    assert load_settings(path).graph_groups == [[1, 2], [3]]


def test_dark_mode_round_trip(tmp_path: Path):
    path = tmp_path / "settings.json"
    save_settings(Settings(dark_mode=True), path)
    assert load_settings(path).dark_mode is True


def test_dark_mode_defaults_to_light_when_invalid(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"dark_mode": "yes"}))
    assert load_settings(path).dark_mode is False


def test_missing_graph_groups_defaults_to_empty(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"port": "/dev/ttyUSB0"}))
    assert load_settings(path).graph_groups == []


def test_gap_range_round_trip(tmp_path: Path):
    path = tmp_path / "settings.json"
    save_settings(Settings(gap_min=-20.0, gap_max=150.0), path)
    loaded = load_settings(path)
    assert (loaded.gap_min, loaded.gap_max) == (-20.0, 150.0)


def test_gap_range_defaults_to_automatic_when_invalid(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"gap_min": "low", "gap_max": True}))
    loaded = load_settings(path)
    assert (loaded.gap_min, loaded.gap_max) == (None, None)
