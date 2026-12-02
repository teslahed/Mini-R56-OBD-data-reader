import csv
from datetime import datetime
from pathlib import Path

import pytest

from obd_reader.logger import CsvLogger, format_elapsed
from obd_reader.variables import Variable, load_variables, save_variables


def test_identified_variable_decodes_and_formats():
    var = Variable(address=0x009E, name="Eng_nAvrg", unit="rpm", scale=0.25, decimals=1)
    raw = bytes([0x0D, 0x40])
    assert var.decode(raw) == 0x0D40 * 0.25
    assert var.format_value(raw) == "848.0"
    assert var.column_label() == "Eng_nAvrg [rpm] (0x009E)"


def test_label_overrides_name_in_log_header_and_survives_csv(tmp_path: Path):
    var = Variable(address=0x009E, name="Eng_nAvrg", label="Engine speed", unit="rpm", scale=0.125, poll=True)
    assert var.display_name == "Engine speed"
    assert var.column_label() == "Engine speed [rpm] (0x009E)"
    assert Variable(address=0x009E, name="Eng_nAvrg", scale=0.125).display_name == "Eng_nAvrg"
    path = tmp_path / "vars.csv"
    save_variables([var], path)
    assert load_variables(path)[0].label == "Engine speed"


def test_search_matches_name_label_unit_and_address_case_insensitively():
    var = Variable(address=0x009E, name="Eng_nAvrg", label="Engine speed", unit="rpm")
    assert var.matches("")
    assert var.matches("ENGINE")
    assert var.matches("eng_navrg")
    assert var.matches("RPM")
    assert var.matches("0x009e")
    assert var.matches("009E")
    assert not var.matches("coolant")


def test_search_requires_every_term_to_match():
    var = Variable(address=0x009E, name="Eng_nAvrg", label="Engine speed", unit="rpm")
    assert var.matches("engine rpm")
    assert not var.matches("engine coolant")


def test_unidentified_variable_shows_raw_decimal():
    var = Variable(address=0x1234, length=2)
    assert not var.identified
    assert var.format_value(bytes([0x01, 0x02])) == "258"
    assert var.column_label() == "Unidentified 0x1234 (raw)"


def test_variables_round_trip_through_csv(tmp_path: Path):
    path = tmp_path / "vars.csv"
    original = [
        Variable(address=0x0091, name="BPSCD_pOutVal", unit="hPa", scale=0.125, decimals=1, poll=True, verified=True),
        Variable(address=0x0010, length=2, notes="unknown"),
    ]
    save_variables(original, path)
    loaded = load_variables(path)
    assert sorted(loaded, key=lambda v: v.address) == sorted(original, key=lambda v: v.address)
    assert load_variables(tmp_path / "missing.csv") == []


def test_logger_writes_readable_header_and_carries_values(tmp_path: Path):
    variables = [
        Variable(address=0x009E, name="Eng_nAvrg", unit="rpm", scale=0.125, decimals=0, poll=True),
        Variable(address=0x1234, length=2, poll=True),
    ]
    logger = CsvLogger(tmp_path, variables)
    path = logger.start(datetime(2026, 1, 1, 12, 0, 0))
    logger.write_cycle({0x009E: bytes([0x0D, 0x40])}, datetime(2026, 1, 1, 12, 0, 0))
    logger.write_cycle(
        {0x009E: bytes([0x0D, 0x40]), 0x1234: bytes([0x00, 0x07])}, datetime(2026, 1, 1, 12, 0, 1, 500000)
    )
    logger.stop()

    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == ["Time", "Elapsed [s]", "Eng_nAvrg [rpm] (0x009E)", "Unidentified 0x1234 (raw)"]
    assert rows[1] == ["2026-01-01T12:00:00.000", "0.0", "424", ""]
    assert rows[2] == ["2026-01-01T12:00:01.500", "1.5", "424", "7"]


def test_logger_refuses_double_start_and_write_before_start(tmp_path: Path):
    logger = CsvLogger(tmp_path, [Variable(address=0x0001)])
    with pytest.raises(RuntimeError):
        logger.write_cycle({}, datetime.now())
    logger.start()
    try:
        with pytest.raises(RuntimeError):
            logger.start()
    finally:
        logger.stop()


def test_shipped_variables_file_is_loadable_and_polls_changing_signals():
    variables = load_variables()
    assert len(variables) >= 330
    polled = [v for v in variables if v.poll]
    assert any(v.name == "Eng_nAvrg" and v.poll for v in variables)
    assert 0 < len(polled) < len(variables)


def test_logger_rotates_to_numbered_part_files_at_size_cap(tmp_path: Path):
    variables = [Variable(address=0x009E, name="Eng_nAvrg", unit="rpm", scale=0.25, decimals=1)]
    logger = CsvLogger(tmp_path, variables, max_bytes=120)
    start = datetime(2026, 1, 1, 12, 0, 0)
    first = logger.start(start)
    for second in range(6):
        logger.write_cycle({0x009E: bytes([0x0D, 0x40])}, datetime(2026, 1, 1, 12, 0, second))
    logger.stop()

    parts = sorted(tmp_path.glob("obd_session_*.csv"))
    assert len(parts) > 1
    assert first.name == "obd_session_20260101_120000.csv"
    assert parts[0] == first
    rows = []
    for part in parts:
        with part.open(newline="", encoding="utf-8") as fh:
            lines = list(csv.reader(fh))
        assert lines[0] == ["Time", "Elapsed [s]", "Eng_nAvrg [rpm] (0x009E)"]
        rows.extend(lines[1:])
    assert [row[1] for row in rows] == ["0.0", "1.0", "2.0", "3.0", "4.0", "5.0"]
    assert all(len(p.read_bytes()) < 120 + 80 for p in parts)


@pytest.mark.parametrize("seconds, expected", [(0, "0:00:00"), (59.9, "0:00:59"), (61, "0:01:01"), (3725.4, "1:02:05")])
def test_format_elapsed_shows_hours_minutes_seconds(seconds: float, expected: str):
    assert format_elapsed(seconds) == expected
