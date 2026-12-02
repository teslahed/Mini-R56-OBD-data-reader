import pytest

from obd_reader.kwp2000 import (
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
