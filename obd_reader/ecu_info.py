"""ECU identification (service 0x1A and local ID 0x20 via 0x21): read-only, no live data or DTCs."""

from dataclasses import dataclass

from .dde_link import CableError, DdeLink, NegativeResponse
from .kwp2000 import READ_DATA_BY_LOCAL_ID, READ_ECU_IDENTIFICATION

POSITIVE_IDENTIFICATION = 0x5A
POSITIVE_LOCAL_READ = 0x61
ECU_ID_LOCAL_ID = 0x20
# Options the DDE answers on this car. Refused, empty and unwanted ones are left out.
IDENTIFICATION_OPTIONS = (
    0x80, 0x87, 0x89, 0x8B, 0x8E, 0x96, 0x97, 0x9D, 0x9F,
)
KNOWN_OPTIONS = {
    0x80: "Hardware ID, programming date, calibration",
    0x87: "Physical hardware number",
    0x89: "Serial number",
    0x8B: "ECU model description",
}


@dataclass(frozen=True)
class InfoItem:
    label: str
    request: str
    raw: bytes = b""
    error: str = ""
    decoded: str = ""

    @property
    def text(self) -> str:
        if self.decoded:
            return self.decoded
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
    decoder = DECODERS.get(identifier)
    if decoder is None or not raw:
        return InfoItem(label, request, raw=raw)
    try:
        return InfoItem(label, request, raw=raw, decoded=decoder(raw))
    except CableError as exc:
        return InfoItem(label, request, raw=raw, error=f"decode failed: {exc}")


def _bcd(byte: int) -> int:
    high, low = byte >> 4, byte & 0x0F
    if high > 9 or low > 9:
        raise CableError(f"byte 0x{byte:02X} is not BCD")
    return high * 10 + low


def bcd_number(data: bytes) -> str:
    return "".join(f"{_bcd(byte):02d}" for byte in data)


def _bcd_date(data: bytes) -> str:
    if len(data) != 4:
        raise CableError("date needs 4 bytes")
    year = int(bcd_number(data[:2]))
    month = _bcd(data[2])
    day = _bcd(data[3])
    if not (1 <= month <= 12 and 1 <= day <= 31):
        raise CableError(f"invalid date {day:02d}.{month:02d}.{year}")
    return f"{day:02d}.{month:02d}.{year}"


def programming_date(payload: bytes) -> str:
    """Decode the programming date (BCD year, month, day) at payload bytes 12-15 of a 0x80 reply."""
    if len(payload) < 16:
        raise CableError("reply too short for programming date")
    return _bcd_date(payload[12:16])


def _bcd_number_field(data: bytes) -> str:
    if len(data) < 6:
        raise CableError("reply too short for number field")
    return bcd_number(data[2:6])


DECODERS = {
    0x80: lambda raw: f"hardware {_bcd_number_field(raw)}, programming {programming_date(raw)}",
    0x87: lambda raw: f"physical hardware {_bcd_number_field(raw)}",
    0x96: lambda raw: f"software {_bcd_number_field(raw)}",
    0x9D: _bcd_date,
}


def _date_item(identification: InfoItem) -> InfoItem:
    label = "Programming date (from 0x80)"
    try:
        decoded = programming_date(identification.raw)
    except CableError as exc:
        return InfoItem(label, identification.request, raw=identification.raw, error=str(exc))
    return InfoItem(label, identification.request, raw=identification.raw, decoded=decoded)


def read_ecu_info(link: DdeLink) -> tuple[InfoItem, ...]:
    items: list[InfoItem] = []
    for option in IDENTIFICATION_OPTIONS:
        item = _query(link, READ_ECU_IDENTIFICATION, option, POSITIVE_IDENTIFICATION,
                      KNOWN_OPTIONS.get(option, f"Identification option 0x{option:02X}"))
        items.append(item)
        if option == 0x80 and item.raw:
            items.append(_date_item(item))
    items.append(_query(link, READ_DATA_BY_LOCAL_ID, ECU_ID_LOCAL_ID, POSITIVE_LOCAL_READ, "ECU ID (local 0x20)"))
    return tuple(items)
