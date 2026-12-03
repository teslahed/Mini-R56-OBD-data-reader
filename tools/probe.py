"""Read-only K-line probe for the MINI R56 ECU (Bosch EDC16C35).

Performs a fast init, starts a standard diagnostic session, reads ECU
identification and DTC status, then exits. Only allowlisted read services
are sent. Raw traffic is printed and saved to logs/probe_<timestamp>.txt.

Usage: python -m tools.probe [--port PORT] [--target 0x12] [--init fast|5baud] [--no-echo]
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import serial

from obd_reader.dde_link import find_cable_port
from obd_reader.kwp2000 import checksum, decode_response, encode_request, is_negative_response

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
BAUD = 10400
TESTER = 0xF1
FUNCTIONAL = 0x33
RESPONSE_TIMEOUT = 0.5
FIVE_BAUD_BIT = 0.2
SESSION_REQUEST = bytes([0x10, 0x81])
IDENT_IDS = (0x87, 0x90, 0x91, 0x92, 0x9A)
DTC_REQUEST = bytes([0x18, 0x02, 0xFF, 0x00])


class Trace:
    def __init__(self, path: Path) -> None:
        self._fh = path.open("w", encoding="utf-8")

    def line(self, text: str) -> None:
        stamp = datetime.now().isoformat(timespec="milliseconds")
        out = f"{stamp} {text}"
        print(out)
        self._fh.write(out + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def read_exact(ser: serial.Serial, count: int) -> bytes:
    buf = b""
    deadline = time.monotonic() + RESPONSE_TIMEOUT
    while len(buf) < count and time.monotonic() < deadline:
        buf += ser.read(count - len(buf))
    return buf


def read_frame(ser: serial.Serial) -> bytes:
    header = read_exact(ser, 1)
    if not header:
        return b""
    length = header[0] & 0x3F
    if length == 0:
        return header + read_exact(ser, 1) + read_exact(ser, 3)
    return header + read_exact(ser, 3 + length)


def exchange(ser: serial.Serial, trace: Trace, request: bytes, echo: bool, label: str) -> bytes:
    ser.reset_input_buffer()
    trace.line(f"TX {label}: {request.hex(' ')}")
    ser.write(request)
    if echo:
        echoed = read_exact(ser, len(request))
        if echoed != request:
            trace.line(f"   note: echo mismatch, got {echoed.hex(' ') or '(nothing)'}")
    response = read_frame(ser)
    if response:
        trace.line(f"RX {label}: {response.hex(' ')}")
    else:
        trace.line(f"RX {label}: (no response)")
    return response


def wake_up(ser: serial.Serial) -> None:
    ser.break_condition = True
    time.sleep(0.025)
    ser.break_condition = False
    time.sleep(0.025)


def fast_init(ser: serial.Serial, trace: Trace, echo: bool) -> bool:
    wake_up(ser)
    request = bytes([0xC1, FUNCTIONAL, TESTER, 0x81])
    request += bytes([checksum(request)])
    response = exchange(ser, trace, request, echo, "StartCommunication")
    if not response:
        return False
    try:
        frame = decode_response(response)
    except ValueError as exc:
        trace.line(f"   note: could not decode init response: {exc}")
        return False
    trace.line(f"   keybytes/data from ECU: {frame.data.hex(' ')}")
    return True


def five_baud_init(ser: serial.Serial, trace: Trace, target: int, echo: bool) -> bool:
    trace.line(f"5-baud init: bit-banging address 0x{target:02X} at 5 bps")
    bits = [0] + [(target >> i) & 1 for i in range(8)] + [1]
    for bit in bits:
        ser.break_condition = bit == 0
        time.sleep(FIVE_BAUD_BIT)
    ser.break_condition = False
    ser.reset_input_buffer()
    keys = read_exact(ser, 3)
    trace.line(f"RX sync/keybytes: {keys.hex(' ') or '(no response)'}")
    if len(keys) != 3 or keys[0] != 0x55:
        return False
    time.sleep(0.03)
    inverted = (~keys[2]) & 0xFF
    ser.reset_input_buffer()
    trace.line(f"TX inverted KB2: {inverted:02x}")
    ser.write(bytes([inverted]))
    if echo:
        read_exact(ser, 1)
    ecu_addr = read_exact(ser, 1)
    trace.line(f"RX inverted address: {ecu_addr.hex(' ') or '(no response)'}")
    return len(ecu_addr) == 1 and ecu_addr[0] == (~target) & 0xFF


def service(ser: serial.Serial, trace: Trace, target: int, echo: bool, data: bytes, label: str) -> None:
    request = encode_request(target, TESTER, data)
    response = exchange(ser, trace, request, echo, label)
    if not response:
        return
    try:
        frame = decode_response(response)
    except ValueError as exc:
        trace.line(f"   note: could not decode: {exc}")
        return
    if is_negative_response(frame):
        trace.line(f"   negative response: service 0x{frame.data[1]:02X}, code 0x{frame.data[2]:02X}")
    else:
        trace.line(f"   payload: {frame.data.hex(' ')}")


def run(port: str, target: int, echo: bool, init: str) -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    trace = Trace(LOG_DIR / f"probe_{datetime.now():%Y%m%d_%H%M%S}.txt")
    try:
        trace.line(f"READ-ONLY PROBE port={port} init={init} target=0x{target:02X} tester=0x{TESTER:02X} echo={echo}")
        with serial.Serial(port, BAUD, timeout=RESPONSE_TIMEOUT) as ser:
            if init == "5baud":
                ready = five_baud_init(ser, trace, target, echo)
            else:
                ready = fast_init(ser, trace, echo)
            if not ready:
                trace.line("RESULT: no valid init response. Check cable, ignition on, and port.")
                return 1
            service(ser, trace, target, echo, SESSION_REQUEST, "StartDiagnosticSession")
            for ident in IDENT_IDS:
                service(ser, trace, target, echo, bytes([0x1A, ident]), f"ReadECUIdentification 0x{ident:02X}")
            service(ser, trace, target, echo, DTC_REQUEST, "ReadDTCByStatus")
        trace.line("RESULT: probe finished")
        return 0
    except serial.SerialException as exc:
        trace.line(f"RESULT: serial error: {exc}")
        return 1
    finally:
        trace.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only K-line probe")
    parser.add_argument("--port", help="serial port (default: the FTDI cable found automatically)")
    parser.add_argument("--target", type=lambda v: int(v, 0), default=0x12)
    parser.add_argument("--no-echo", action="store_true", help="adapter does not echo transmitted bytes")
    parser.add_argument("--init", choices=("fast", "5baud"), default="fast")
    args = parser.parse_args()
    port = args.port or find_cable_port()
    if port is None:
        sys.exit("No FTDI cable found. Pass --port explicitly.")
    sys.exit(run(port, args.target, echo=not args.no_echo, init=args.init))


if __name__ == "__main__":
    main()
