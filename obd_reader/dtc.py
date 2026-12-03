"""Stored diagnostic trouble codes: read with ReadDTCByStatus (0x18) and parse the raw codes."""

import csv
from dataclasses import dataclass
from pathlib import Path

from .dde_link import DdeLink

READ_DTC_REQUEST = bytes([0x18, 0x02, 0xFF, 0xFF])
POSITIVE_DTC_REPLY = 0x58
RECORD_LENGTH = 3
SYMPTOMS = {
    0x0: "no matching symptom",
    0x1: "signal above threshold",
    0x2: "signal below threshold",
    0x4: "no signal",
    0x8: "implausible signal",
}
PRESENCE = {  # Bits 5-6 and bit 7 meanings are unverified against ISTA.
    0: "never occurred",
    1: "not present now, stored earlier",
    2: "present now, not yet stored",
    3: "present now and stored",
}


@dataclass(frozen=True)
class DtcRecord:
    code: str
    status: int


def describe_status(status: int) -> str:
    symptom = SYMPTOMS.get(status & 0x0F, f"symptom 0x{status & 0x0F:X}")
    conditions = "test conditions not yet met" if status & 0x10 else "test conditions met"
    presence = PRESENCE[(status >> 5) & 0x03]
    lamp = "warning lamp" if status & 0x80 else "no warning lamp"
    return f"{symptom}, {conditions}, {presence}, {lamp}"


def describe_code(code: str, notes: dict[str, str]) -> str:
    return notes.get(code, "")


def load_notes(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["code"]: row["description"] for row in csv.DictReader(handle) if row["code"]}


def save_notes(notes: dict[str, str], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("code", "description"))
        writer.writeheader()
        for code in sorted(notes):
            if notes[code]:
                writer.writerow({"code": code, "description": notes[code]})


def parse_dtc_reply(data: bytes) -> list[DtcRecord]:
    if len(data) < 2 or data[0] != POSITIVE_DTC_REPLY:
        raise ValueError(f"not a DTC reply: {data.hex(' ')}")
    count = data[1]
    body = data[2:]
    if len(body) != count * RECORD_LENGTH:
        raise ValueError(f"DTC reply says {count} codes but carries {len(body)} bytes")
    return [
        DtcRecord(code=body[i:i + 2].hex().upper(), status=body[i + 2])
        for i in range(0, len(body), RECORD_LENGTH)
    ]


def read_dtcs(link: DdeLink) -> list[DtcRecord]:
    return parse_dtc_reply(link.request(READ_DTC_REQUEST))
