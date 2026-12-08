"""ECU identification (service 0x1A and local ID 0x20 via 0x21): read-only, no live data or DTCs."""

from dataclasses import dataclass

from .dde_link import CableError, DdeLink, NegativeResponse
from .kwp2000 import READ_DATA_BY_LOCAL_ID, READ_ECU_IDENTIFICATION

POSITIVE_IDENTIFICATION = 0x5A
POSITIVE_LOCAL_READ = 0x61
ECU_ID_LOCAL_ID = 0x20
IDENTIFICATION_OPTIONS = tuple(range(0x80, 0xA0))
KNOWN_OPTIONS = {
    0x80: "Hardware ID, programming date, calibration",
    0x87: "Software ID",
}


@dataclass(frozen=True)
class InfoItem:
    label: str
    request: str
    raw: bytes = b""
    error: str = ""

    @property
    def text(self) -> str:
        return ascii_text(self.raw) if self.raw else self.error


def ascii_text(data: bytes) -> str:
    return "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in data).strip()


def parse_positive_reply(reply: bytes, positive: int, identifier: int) -> bytes:
    if len(reply) < 2 or reply[0] != positive or reply[1] != identifier:
        raise CableError(f"unexpected reply {reply.hex(' ')}")
    return reply[2:]


def _query(link: DdeLink, service: int, identifier: int, positive: int, label: str) -> InfoItem:
    request = f"{service:02X} {identifier:02X}"
    try:
        raw = parse_positive_reply(link.request(bytes([service, identifier])), positive, identifier)
    except NegativeResponse as exc:
        return InfoItem(label, request, error=f"not supported (NRC 0x{exc.nrc:02X})")
    except CableError as exc:
        return InfoItem(label, request, error=str(exc))
    return InfoItem(label, request, raw=raw)


def read_ecu_info(link: DdeLink) -> tuple[InfoItem, ...]:
    items = [
        _query(link, READ_ECU_IDENTIFICATION, option, POSITIVE_IDENTIFICATION,
               KNOWN_OPTIONS.get(option, f"Identification option 0x{option:02X}"))
        for option in IDENTIFICATION_OPTIONS
    ]
    items.append(_query(link, READ_DATA_BY_LOCAL_ID, ECU_ID_LOCAL_ID, POSITIVE_LOCAL_READ, "ECU ID (local 0x20)"))
    return tuple(items)
