import pytest

from obd_reader.dtc import READ_DTC_REQUEST, DtcRecord, describe_status, parse_dtc_reply
from obd_reader.kwp2000 import encode_request


def test_describe_status_names_each_set_bit():
    assert describe_status(0x68) == "implausible signal, test conditions met, present now and stored, no warning lamp"
    assert describe_status(0x01) == "signal above threshold, test conditions met, never occurred, no warning lamp"
    assert describe_status(0x10) == "no matching symptom, test conditions not yet met, never occurred, no warning lamp"


def test_single_code_from_car():
    assert parse_dtc_reply(bytes.fromhex("58 01 43 DF 68")) == [DtcRecord(code="43DF", status=0x68)]


def test_no_codes():
    assert parse_dtc_reply(bytes.fromhex("58 00")) == []


def test_multiple_codes_are_split_in_order():
    records = parse_dtc_reply(bytes.fromhex("58 02 43 DF 68 01 2A 10"))
    assert records == [DtcRecord(code="43DF", status=0x68), DtcRecord(code="012A", status=0x10)]


def test_count_must_match_length():
    with pytest.raises(ValueError):
        parse_dtc_reply(bytes.fromhex("58 02 43 DF 68"))


def test_negative_or_wrong_service_is_rejected():
    with pytest.raises(ValueError):
        parse_dtc_reply(bytes.fromhex("7F 18 12"))


def test_request_passes_read_only_allowlist():
    frame = encode_request(0x12, 0xF1, READ_DTC_REQUEST)
    assert frame[3] == 0x18


def test_dtc_log_round_trip_keeps_codes_status_and_failed_reads(tmp_path):
    from datetime import datetime

    from obd_reader.dtc import ModuleDtcs, read_dtc_log, write_dtc_log

    modules = (
        ModuleDtcs(name="DDE", address=0x12, records=(DtcRecord(code="43DF", status=0x68),)),
        ModuleDtcs(name="KOMBI", address=0x60, records=()),
        ModuleDtcs(name="CAS (Car Access System)", address=0x40, error="no reply"),
    )
    when = datetime(2026, 12, 5, 9, 30, 15)
    path = write_dtc_log(modules, {"43DF": "Boost sensor"}, tmp_path, when)

    assert path.name == "dtc_log_20261205_093015.csv"
    stamp, rows = read_dtc_log(path)
    assert stamp == "2026-12-05T09:30:15"
    assert [(r["Module"], r["Code"], r["Status"]) for r in rows] == [
        ("DDE", "43DF", "68"),
        ("KOMBI", "", ""),
        ("CAS (Car Access System)", "", ""),
    ]
    assert rows[0]["Description"] == "Boost sensor"
    assert rows[0]["Status meaning"].startswith("implausible signal")
    assert rows[2]["Description"] == "Read failed: no reply"


def test_opened_log_lists_failed_rows_last_even_when_file_has_them_first(tmp_path):
    from obd_reader.dtc import read_dtc_log

    path = tmp_path / "dtc_log_20261207_121836.csv"
    path.write_text(
        "Time,Module,Code,Status,Status meaning,Description\n"
        "2026-12-07T12:18:36,EGS,,,,\"Read failed: timeout: expected 3 bytes, got 0\"\n"
        "2026-12-07T12:18:36,DDE,,,,No stored DTCs\n"
        "2026-12-07T12:18:36,RDC,,,,\"Read failed: timeout: expected 3 bytes, got 0\"\n"
        "2026-12-07T12:18:36,DSC,5E5C,F0,warning,DSC: Brake pad wear\n",
        encoding="utf-8",
    )
    _, rows = read_dtc_log(path)
    assert [r["Module"] for r in rows] == ["DDE", "DSC", "EGS", "RDC"]


def test_reading_a_csv_that_is_not_a_dtc_log_is_rejected(tmp_path):
    from obd_reader.dtc import read_dtc_log

    path = tmp_path / "obd_session_20261205_093015.csv"
    path.write_text("Time,Elapsed [s],0x000C RPM\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_dtc_log(path)


def test_clear_reply_must_be_positive_clear_response():
    from obd_reader.dtc import check_clear_reply
    from obd_reader.dde_link import CableError

    check_clear_reply(bytes.fromhex("54"))
    with pytest.raises(CableError):
        check_clear_reply(bytes.fromhex("7F 14 22"))
    with pytest.raises(CableError):
        check_clear_reply(b"")



def test_failed_modules_are_listed_last_and_keep_read_order():
    from obd_reader.dtc import ModuleDtcs, order_for_display

    modules = (
        ModuleDtcs(name="KOMBI", address=0x60, error="no reply"),
        ModuleDtcs(name="DDE", address=0x12, records=(DtcRecord(code="43DF", status=0x68),)),
        ModuleDtcs(name="RLS", address=0x0E, error="timeout"),
        ModuleDtcs(name="DSC", address=0x29, records=()),
    )
    assert [m.name for m in order_for_display(modules)] == ["DDE", "DSC", "KOMBI", "RLS"]



def test_dtc_log_lists_failed_modules_last(tmp_path):
    from datetime import datetime

    from obd_reader.dtc import ModuleDtcs, read_dtc_log, write_dtc_log

    modules = (
        ModuleDtcs(name="EGS", address=0x18, error="timeout"),
        ModuleDtcs(name="DDE", address=0x12, records=(DtcRecord(code="43DF", status=0x68),)),
        ModuleDtcs(name="RDC", address=0x40, error="timeout"),
        ModuleDtcs(name="KOMBI", address=0x60, records=()),
    )
    path = write_dtc_log(modules, {}, tmp_path, datetime(2026, 12, 5, 9, 30, 15))
    _, rows = read_dtc_log(path)
    assert [r["Module"] for r in rows] == ["DDE", "KOMBI", "EGS", "RDC"]
