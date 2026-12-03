"""Read-only scan of candidate ECU addresses on the MINI R56 K+DCAN link.

For each address: StartCommunication (0x81), then ReadECUIdentification 0x1A 0x80,
then ReadDTCByStatus 0x18 0x02 0xFF 0xFF. The last two run only if the module
answered the first step. Only allowlisted services are sent (enforced by
obd_reader.kwp2000.encode_request). Results are printed and saved to
logs/module_scan_<timestamp>.txt.

Usage: python -m tools.module_scan [--port PORT] [--addresses 0x60,0x29,...]
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from obd_reader.dde_link import CableError, DdeLink, NegativeResponse, find_cable_port

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
DEFAULT_ADDRESSES = (0x60, 0x29, 0x72, 0x40, 0x44)
START_COMMUNICATION = bytes([0x81])
IDENTIFICATION = bytes([0x1A, 0x80])
READ_DTC_ALL = bytes([0x18, 0x02, 0xFF, 0xFF])


class Trace:
    def __init__(self, path: Path) -> None:
        self._fh = path.open("w", encoding="utf-8")

    def line(self, text: str) -> None:
        print(text)
        self._fh.write(text + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def step(link: DdeLink, trace: Trace, target: int, label: str, data: bytes) -> bool:
    try:
        payload = link.request(data, target=target)
    except NegativeResponse as exc:
        trace.line(f"   {label}: negative response NRC 0x{exc.nrc:02X} (service 0x{exc.service:02X})")
        return True
    except CableError as exc:
        trace.line(f"   {label}: no valid reply ({exc})")
        return False
    trace.line(f"   {label}: payload {payload.hex(' ')}")
    return True


def scan_address(link: DdeLink, trace: Trace, target: int) -> None:
    trace.line(f"0x{target:02X}:")
    if not step(link, trace, target, "StartCommunication 81", START_COMMUNICATION):
        trace.line("   -> no response, skipping further steps")
        return
    step(link, trace, target, "ReadECUIdentification 1A 80", IDENTIFICATION)
    step(link, trace, target, "ReadDTCByStatus 18 02 FF FF", READ_DTC_ALL)


def run(port: str, addresses: tuple[int, ...]) -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    trace = Trace(LOG_DIR / f"module_scan_{datetime.now():%Y%m%d_%H%M%S}.txt")
    try:
        trace.line(f"READ-ONLY MODULE SCAN port={port} started {datetime.now().isoformat(timespec='seconds')}")
        with DdeLink(port) as link:
            for target in addresses:
                scan_address(link, trace, target)
        trace.line("RESULT: scan finished")
        return 0
    except CableError as exc:
        trace.line(f"RESULT: cable error: {exc}")
        return 1
    finally:
        trace.close()


def parse_addresses(text: str) -> tuple[int, ...]:
    return tuple(int(part, 0) for part in text.split(","))


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only module address scan")
    parser.add_argument("--port", help="serial port (default: the FTDI cable found automatically)")
    parser.add_argument(
        "--addresses",
        type=parse_addresses,
        default=DEFAULT_ADDRESSES,
        help="comma-separated hex addresses (default: 0x60,0x29,0x72,0x40,0x44)",
    )
    args = parser.parse_args()
    port = args.port or find_cable_port()
    if port is None:
        sys.exit("No FTDI cable found. Pass --port explicitly.")
    sys.exit(run(port, args.addresses))


if __name__ == "__main__":
    main()
