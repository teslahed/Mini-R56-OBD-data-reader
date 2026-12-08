import pytest

from obd_reader.kwp2000 import (
    answers_request,
    dynamic_define_request,
    Frame,
    ReadOnlyViolation,
    checksum,
    decode_response,
    encode_request,
    is_negative_response,
)


def test_encode_request_builds_header_and_checksum():
    frame = encode_request(target=0x12, source=0xF1, data=bytes([0x3E]))
    assert frame[:4] == bytes([0x81, 0x12, 0xF1, 0x3E])
    assert frame[-1] == checksum(frame[:-1])


def test_encode_rejects_write_service():
    with pytest.raises(ReadOnlyViolation):
        encode_request(0x12, 0xF1, bytes([0x2E, 0x01, 0x02]))


def test_encode_rejects_empty_payload():
    with pytest.raises(ValueError):
        encode_request(0x12, 0xF1, b"")


def test_decode_long_form_response_reads_length_from_fourth_byte():
    data = bytes.fromhex("5A 8E 42 4D 57 20 45 44 43 31 36 43 20 5B 50 5F 34 38 36 2E 38 2E 55 2E 33 5D")
    body = bytes([0x80, 0xF1, 0x12, len(data)]) + data
    frame = decode_response(body + bytes([checksum(body)]), expected_source=0x12)
    assert frame.data == data


def test_decode_round_trip_response():
    body = bytes([0x83, 0xF1, 0x12, 0x61, 0x01, 0x02])
    frame = decode_response(body + bytes([checksum(body)]))
    assert frame == Frame(target=0xF1, source=0x12, data=bytes([0x61, 0x01, 0x02]))
    assert not is_negative_response(frame)


def test_decode_rejects_bad_checksum():
    body = bytes([0x82, 0xF1, 0x12, 0x61, 0x01])
    with pytest.raises(ValueError):
        decode_response(body + bytes([0x00]))


def test_negative_response_detected():
    body = bytes([0x83, 0xF1, 0x12, 0x7F, 0x21, 0x12])
    assert is_negative_response(decode_response(body + bytes([checksum(body)])))


def test_dynamic_define_request_builds_id_10_define():
    assert dynamic_define_request(0x009E) == bytes([0x2C, 0x10, 0x00, 0x9E])


def test_dynamic_define_request_rejects_out_of_range_address():
    with pytest.raises(ValueError):
        dynamic_define_request(0x10000)


def test_answers_request_rejects_stale_identifier_reply():
    assert not answers_request(bytes([0x1A, 0x96]), bytes.fromhex("5A 90 54 5A 35 34 38 34 31"))


def test_answers_request_accepts_matching_identifier_reply():
    assert answers_request(bytes([0x1A, 0x96]), bytes.fromhex("5A 96 00 00 07 79 76 39"))


def test_answers_request_matches_negative_reply_service():
    assert answers_request(bytes([0x1A, 0x95]), bytes.fromhex("7F 1A 12"))
    assert not answers_request(bytes([0x1A, 0x95]), bytes.fromhex("7F 21 12"))


def test_answers_request_accepts_one_byte_start_communication_reply():
    assert answers_request(bytes([0x81]), bytes.fromhex("C1"))


def test_answers_request_accepts_dynamic_define_reply():
    assert answers_request(bytes([0x2C, 0x10, 0x00, 0x9E]), bytes.fromhex("6C 10"))


def test_encode_allows_only_dynamic_define_with_id_10():
    frame = encode_request(0x12, 0xF1, dynamic_define_request(0x0091))
    assert frame[:4] == bytes([0x84, 0x12, 0xF1, 0x2C])
    with pytest.raises(ReadOnlyViolation):
        encode_request(0x12, 0xF1, bytes([0x2C, 0x20, 0x00, 0x91]))
    with pytest.raises(ReadOnlyViolation):
        encode_request(0x12, 0xF1, bytes([0x2C, 0x10, 0x00]))


def test_encode_allows_start_communication_and_read():
    assert encode_request(0x12, 0xF1, bytes([0x81]))[3] == 0x81
    assert encode_request(0x12, 0xF1, bytes([0x21, 0x10]))[3] == 0x21


def test_encode_allows_only_default_session_start():
    assert encode_request(0x12, 0xF1, bytes([0x10, 0x81]))[3] == 0x10
    for data in (bytes([0x10]), bytes([0x10, 0x89]), bytes([0x10, 0x60]), bytes([0x10, 0x81, 0x00])):
        with pytest.raises(ReadOnlyViolation):
            encode_request(0x12, 0xF1, data)


def test_encode_allows_only_safe_tester_present_subfunctions():
    assert encode_request(0x12, 0xF1, bytes([0x3E, 0x80]))[3] == 0x3E
    assert encode_request(0x12, 0xF1, bytes([0x3E, 0x00]))[3] == 0x3E
    with pytest.raises(ReadOnlyViolation):
        encode_request(0x12, 0xF1, bytes([0x3E, 0x01]))


def test_decode_rejects_reply_from_unexpected_source():
    raw = bytes([0x83, 0xF1, 0x29, 0x61, 0x01, 0x02])
    raw += bytes([checksum(raw)])
    assert decode_response(raw, expected_source=0x29).source == 0x29
    with pytest.raises(ValueError):
        decode_response(raw, expected_source=0x12)


def test_clear_dtc_is_allowed_only_as_exact_request_to_dde():
    from obd_reader.kwp2000 import CLEAR_DTC_REQUEST

    assert encode_request(0x12, 0xF1, CLEAR_DTC_REQUEST)[3] == 0x14
    for target in (0x60, 0x29, 0x40, 0x72):
        assert encode_request(target, 0xF1, CLEAR_DTC_REQUEST)[3] == 0x14
    with pytest.raises(ReadOnlyViolation):
        encode_request(0x13, 0xF1, CLEAR_DTC_REQUEST)
    for data in (bytes([0x14, 0xFF, 0x00]), bytes([0x14, 0x00, 0x00]), bytes([0x14, 0xFF]), bytes([0x14])):
        with pytest.raises(ReadOnlyViolation):
            encode_request(0x12, 0xF1, data)


def test_every_clear_module_is_allowed_and_new_read_modules_are_not_clear_targets():
    from obd_reader.dtc import CLEAR_MODULES, DTC_MODULES
    from obd_reader.kwp2000 import CLEAR_DTC_REQUEST, CLEAR_DTC_TARGETS

    assert {address for address, _name in CLEAR_MODULES} == set(CLEAR_DTC_TARGETS)
    assert {0x00, 0x01, 0x02, 0x18, 0x20, 0x30, 0x36, 0x37, 0x41, 0x45, 0x56, 0x62, 0x63, 0x64, 0x67, 0x71, 0x73, 0x78} <= {address for address, _name in DTC_MODULES}
    for address, _name in CLEAR_MODULES:
        assert encode_request(address, 0xF1, CLEAR_DTC_REQUEST)[3] == 0x14
    with pytest.raises(ReadOnlyViolation):
        encode_request(0x78, 0xF1, CLEAR_DTC_REQUEST)
