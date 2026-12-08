import pytest

from obd_reader.dde_link import CableError
from obd_reader.ecu_info import (
    IDENTIFICATION_OPTIONS,
    InfoItem,
    ascii_text,
    DECODERS,
    _bcd_number_field,
    parse_positive_reply,
    programming_date,
)


def test_identification_reply_returns_payload_after_echoed_option():
    reply = bytes.fromhex("5A 87 30 37 37 39 38 37 34")
    assert parse_positive_reply(reply, 0x5A, 0x87) == bytes.fromhex("30 37 37 39 38 37 34")


def test_identification_reply_with_wrong_option_is_rejected():
    with pytest.raises(CableError):
        parse_positive_reply(bytes.fromhex("5A 80 30"), 0x5A, 0x87)


def test_short_reply_is_rejected():
    with pytest.raises(CableError):
        parse_positive_reply(bytes.fromhex("5A"), 0x5A, 0x80)


def test_programming_date_decodes_bcd_from_logged_0x80_reply():
    payload = bytes.fromhex("00 00 09 22 62 38 c4 09 06 a0 53 41 20 10 02 11 04 00 00 00 02 05 07")
    assert programming_date(payload) == "11.02.2010"


def test_programming_date_decodes_second_logged_0x80_reply():
    payload = bytes.fromhex("00 00 06 79 32 33 04 05 0e e0 4e 58 20 10 02 06 42 00 14")
    assert programming_date(payload) == "06.02.2010"


def test_programming_date_decodes_dde_0x12_reply():
    payload = bytes.fromhex(
        "00 00 07 82 39 34 00 07 00 22 44 56 20 10 02 15 08 08 02 30 38 55 33 03 03 01 00 00 00 00 00 07 79 87 74 31 72 93 47 30 30 38 39 53 35 30 30 30 38 39 53 35 30 41 38 55 33 42"
    )
    assert programming_date(payload) == "15.02.2010"


def test_bcd_number_fields_decode_hardware_and_software_ids():
    assert _bcd_number_field(bytes.fromhex("00 00 07 82 39 34")) == "07823934"
    assert _bcd_number_field(bytes.fromhex("00 00 07 79 87 74")) == "07798774"
    assert _bcd_number_field(bytes.fromhex("00 00 07 79 76 39")) == "07797639"


def test_bcd_date_decodes_identification_date_option():
    assert DECODERS[0x9D](bytes.fromhex("20 10 02 15")) == "15.02.2010"


def test_identification_option_0x80_shows_hardware_and_programming_date():
    raw = bytes.fromhex("00 00 07 82 39 34 00 07 00 22 44 56 20 10 02 15 08 08 02 30 38 55 33")
    assert DECODERS[0x80](raw) == "hardware 07823934, programming 15.02.2010"


def test_bcd_date_rejects_invalid_month():
    with pytest.raises(CableError):
        DECODERS[0x9D](bytes.fromhex("20 10 13 15"))


def test_programming_date_rejects_non_bcd_byte():
    payload = bytes.fromhex("00 00 06 79 32 33 04 05 0e e0 4e 58 2A 10 02 06")
    with pytest.raises(CableError):
        programming_date(payload)


def test_programming_date_rejects_short_payload():
    with pytest.raises(CableError):
        programming_date(bytes.fromhex("00 00 06"))


def test_ascii_text_replaces_non_printable_bytes():
    assert ascii_text(bytes.fromhex("4F 58 35 39 00 45")) == "OX59.E"


def test_options_cover_the_identification_range():
    assert IDENTIFICATION_OPTIONS[0] == 0x80
    assert IDENTIFICATION_OPTIONS[-1] == 0x9F


def test_info_item_text_shows_error_when_no_data():
    item = InfoItem("Software ID", "1A 87", error="not supported (NRC 0x12)")
    assert item.text == "not supported (NRC 0x12)"


def test_info_item_text_decodes_raw_bytes():
    item = InfoItem("ECU ID", "21 20", raw=b"OX59E8U3  ")
    assert item.text == "OX59E8U3"
