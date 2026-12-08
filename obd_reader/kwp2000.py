"""ISO 14230 (KWP2000) frame encoding/decoding with a read-only service allowlist."""

from dataclasses import dataclass

TESTER_ADDRESS = 0xF1
DDE_ADDRESS = 0x12

START_COMMUNICATION = 0x81
READ_ECU_IDENTIFICATION = 0x1A
READ_DATA_BY_LOCAL_ID = 0x21
DYNAMIC_DEFINE = 0x2C
DYNAMIC_LIST_ID = 0x10
CLEAR_DTC_REQUEST = bytes([0x14, 0xFF, 0xFF])  # ClearDiagnosticInformation, all groups
CLEAR_DTC_TARGETS = frozenset({DDE_ADDRESS, 0x29, 0x60, 0x40, 0x72})  # DTC modules listed in dtc.DTC_MODULES

READ_ONLY_SERVICES = frozenset(
    {
        START_COMMUNICATION,
        0x18,  # ReadDTCByStatus
        0x1A,  # ReadECUIdentification
        READ_DATA_BY_LOCAL_ID,
    }
)
LOCAL_ID_ECHO_SERVICES = frozenset({0x10, READ_ECU_IDENTIFICATION, READ_DATA_BY_LOCAL_ID, DYNAMIC_DEFINE})
DEFAULT_SESSION = bytes([0x10, 0x81])
TESTER_PRESENT = 0x3E
TESTER_PRESENT_SUBFUNCTIONS = (b"\x00", b"\x80")


class ReadOnlyViolation(Exception):
    """Raised when a request uses a service that could change ECU state."""


def is_allowed(data: bytes) -> bool:
    if not data:
        return False
    if data[0] in READ_ONLY_SERVICES:
        return True
    if data[0] == 0x10:
        return data == DEFAULT_SESSION
    if data[0] == TESTER_PRESENT:
        return len(data) == 1 or data[1:] in TESTER_PRESENT_SUBFUNCTIONS
    if data == CLEAR_DTC_REQUEST:
        return True
    return len(data) == 4 and data[0] == DYNAMIC_DEFINE and data[1] == DYNAMIC_LIST_ID


def dynamic_define_request(address: int) -> bytes:
    if not 0 <= address <= 0xFFFF:
        raise ValueError(f"address out of 16-bit range: 0x{address:X}")
    return bytes([DYNAMIC_DEFINE, DYNAMIC_LIST_ID, address >> 8, address & 0xFF])


@dataclass(frozen=True)
class Frame:
    target: int
    source: int
    data: bytes


def checksum(payload: bytes) -> int:
    return sum(payload) & 0xFF


def encode_request(target: int, source: int, data: bytes) -> bytes:
    if not data:
        raise ValueError("request data must not be empty")
    if not is_allowed(data):
        raise ReadOnlyViolation(f"request {data.hex(' ')} is not on the read-only allowlist")
    if data == CLEAR_DTC_REQUEST and target not in CLEAR_DTC_TARGETS:
        raise ReadOnlyViolation(f"clear DTC is only allowed to DTC modules, not 0x{target:02X}")
    if len(data) > 0x3F:
        raise ValueError("payload too long for short-form KWP2000 header")
    body = bytes([0x80 | len(data), target, source]) + data
    return body + bytes([checksum(body)])


def decode_response(raw: bytes, expected_source: int | None = None) -> Frame:
    if len(raw) < 4:
        raise ValueError("frame too short")
    length = raw[0] & 0x3F
    body_start = 3
    if length == 0:
        if len(raw) < 5:
            raise ValueError("long-form frame too short")
        length = raw[3]
        body_start = 4
    if len(raw) != body_start + length + 1:
        raise ValueError(f"frame length mismatch: header says {length}, got {len(raw) - body_start - 1}")
    if checksum(raw[:-1]) != raw[-1]:
        raise ValueError("checksum mismatch")
    if expected_source is not None and raw[2] != expected_source:
        raise ValueError(f"reply from 0x{raw[2]:02X}, expected 0x{expected_source:02X}")
    return Frame(target=raw[1], source=raw[2], data=raw[body_start:body_start + length])


def is_negative_response(frame: Frame) -> bool:
    return frame.data[:1] == b"\x7F"


def answers_request(request: bytes, reply: bytes) -> bool:
    if not reply:
        return False
    if reply[0] == 0x7F:
        return len(reply) > 1 and reply[1] == request[0]
    if reply[0] != request[0] + 0x40:
        return False
    if request[0] in LOCAL_ID_ECHO_SERVICES and len(request) > 1:
        return len(reply) > 1 and reply[1] == request[1]
    return True
