"""Serial transport to the DDE through the K+DCAN adapter (BMW-FAST, 115200 8N1)."""

import time
from types import TracebackType

import serial
from serial.tools import list_ports

from .kwp2000 import (
    DDE_ADDRESS,
    TESTER_ADDRESS,
    Frame,
    answers_request,
    decode_response,
    encode_request,
    is_negative_response,
)

BAUD_RATE = 115200
RESPONSE_PENDING_NRC = 0x78
MAX_PENDING_RESPONSES = 20
MAX_STALE_FRAMES = 5
LONG_FORM_MARKER = 0x00
DISCARD_SETTLE_S = 0.1
FTDI_VENDOR_ID = 0x0403


class CableError(Exception):
    pass


def find_cable_port() -> str | None:
    ports = list_ports.comports()
    for port in ports:
        if port.vid == FTDI_VENDOR_ID:
            return port.device
    return next((port.device for port in ports if "ttyUSB" in port.device), None)


class NegativeResponse(CableError):
    def __init__(self, service: int, nrc: int) -> None:
        super().__init__(f"negative response to service 0x{service:02X}: NRC 0x{nrc:02X}")
        self.service = service
        self.nrc = nrc


class DdeLink:
    def __init__(self, port: str, timeout: float = 1.0) -> None:
        self._serial = serial.Serial(
            port,
            BAUD_RATE,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=timeout,
        )

    def __enter__(self) -> "DdeLink":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._serial.close()

    def request(self, data: bytes, target: int = DDE_ADDRESS) -> bytes:
        telegram = encode_request(target, TESTER_ADDRESS, data)
        self._serial.reset_input_buffer()
        self._serial.write(telegram)
        self._read_echo(telegram)
        for _ in range(MAX_PENDING_RESPONSES):
            frame = self._next_answer(data, target)
            if not is_negative_response(frame):
                return frame.data
            nrc = frame.data[2] if len(frame.data) > 2 else 0
            if nrc == RESPONSE_PENDING_NRC:
                continue
            raise NegativeResponse(frame.data[1] if len(frame.data) > 1 else 0, nrc)
        raise CableError("ECU kept answering with response-pending")

    def _read_echo(self, telegram: bytes) -> None:
        try:
            echo = self._read_exact(len(telegram))
        except CableError:
            self._discard_pending()
            raise
        if echo != telegram:
            self._discard_pending()
            raise CableError(f"cable echo mismatch: sent {telegram.hex(' ')}, got {echo.hex(' ')}")

    def _next_answer(self, data: bytes, target: int) -> Frame:
        for _ in range(MAX_STALE_FRAMES):
            frame = self._read_frame(target)
            if answers_request(data, frame.data):
                return frame
        raise CableError(f"no reply to {data.hex(' ')} from 0x{target:02X}")

    def _read_frame(self, target: int) -> Frame:
        try:
            return decode_response(self._read_telegram(), expected_source=target)
        except ValueError as exc:
            self._discard_pending()
            raise CableError(f"bad reply from 0x{target:02X}: {exc}") from exc
        except CableError:
            self._discard_pending()
            raise

    def _discard_pending(self) -> None:
        time.sleep(DISCARD_SETTLE_S)
        self._serial.reset_input_buffer()

    def _read_telegram(self) -> bytes:
        header = self._read_exact(3)
        if header[0] & 0x3F == LONG_FORM_MARKER:
            length = self._read_exact(1)
            return header + length + self._read_exact(length[0] + 1)
        return header + self._read_exact((header[0] & 0x3F) + 1)

    def _read_exact(self, count: int) -> bytes:
        data = self._serial.read(count)
        if len(data) != count:
            raise CableError(f"timeout: expected {count} bytes, got {len(data)}")
        return data
