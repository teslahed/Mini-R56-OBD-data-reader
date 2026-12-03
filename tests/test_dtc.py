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
