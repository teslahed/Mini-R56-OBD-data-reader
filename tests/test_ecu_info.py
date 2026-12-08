import pytest

from obd_reader.dde_link import CableError
from obd_reader.ecu_info import IDENTIFICATION_OPTIONS, InfoItem, ascii_text, parse_positive_reply


def test_identification_reply_returns_payload_after_echoed_option():
    reply = bytes.fromhex("5A 87 30 37 37 39 38 37 34")
    assert parse_positive_reply(reply, 0x5A, 0x87) == bytes.fromhex("30 37 37 39 38 37 34")


def test_identification_reply_with_wrong_option_is_rejected():
    with pytest.raises(CableError):
        parse_positive_reply(bytes.fromhex("5A 80 30"), 0x5A, 0x87)


def test_short_reply_is_rejected():
    with pytest.raises(CableError):
        parse_positive_reply(bytes.fromhex("5A"), 0x5A, 0x80)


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
