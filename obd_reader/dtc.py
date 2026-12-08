"""Stored diagnostic trouble codes: read with ReadDTCByStatus (0x18) and parse the raw codes."""

import csv
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .dde_link import CableError, DdeLink, NegativeResponse
from .kwp2000 import CLEAR_DTC_REQUEST, CLEAR_DTC_TARGETS, DDE_ADDRESS, START_COMMUNICATION

READ_DTC_REQUEST = bytes([0x18, 0x02, 0xFF, 0xFF])
POSITIVE_DTC_REPLY = 0x58
RECORD_LENGTH = 3
DTC_MODULES = (
    (DDE_ADDRESS, "DDE"),
    (0x00, "JBE (Junction Box Electronics)"),
    (0x01, "ACSM (Crash Safety Module)"),
    (0x02, "SZL (Steering Column Switch Cluster)"),
    (0x18, "EGS (Electronic Transmission Control)"),
    (0x20, "RDC (Tyre Pressure Monitoring)"),
    (0x29, "DSC (Dynamic Stability Control)"),
    (0x30, "EPS (Electric Power Steering)"),
    (0x36, "TEL (Bluetooth / Hands-Free / USB Audio)"),
    (0x37, "AMP (HiFi Amplifier)"),
    (0x40, "CAS (Car Access System)"),
    (0x41, "DWA (Anti-Theft Alarm)"),
    (0x45, "RLS (Rain / Light Sensor)"),
    (0x56, "FZD (Roof Function Center)"),
    (0x60, "KOMBI"),
    (0x62, "RAD (Radio)"),
    (0x63, "CHAMP / CCC / CIC (Visual Boost / Navigation)"),
    (0x64, "PDC (Park Distance Control)"),
    (0x67, "CON (Controller)"),
    (0x71, "AHM (Trailer Module)"),
    (0x72, "FRM"),
    (0x73, "CID (Central Information Display)"),
    (0x78, "IHKA (Heating / Air Conditioning)"),
)
CLEAR_MODULES = tuple((address, name) for address, name in DTC_MODULES if address in CLEAR_DTC_TARGETS)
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


@dataclass(frozen=True)
class ModuleDtcs:
    name: str
    address: int
    records: tuple[DtcRecord, ...] = ()
    error: str = ""


DTC_LOG_COLUMNS = ("Time", "Module", "Code", "Status", "Status meaning", "Description")


def dtc_log_path(directory: Path, when: datetime) -> Path:
    return directory / f"dtc_log_{when.strftime('%Y%m%d_%H%M%S')}.csv"


def write_dtc_log(modules: tuple[ModuleDtcs, ...], notes: dict[str, str], directory: Path, when: datetime) -> Path:
    """One row per stored code. A module with no codes or a failed read still gets one row, so the file shows what was read."""
    directory.mkdir(parents=True, exist_ok=True)
    path = dtc_log_path(directory, when)
    stamp = when.isoformat(timespec="seconds")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(DTC_LOG_COLUMNS)
        for module in order_for_display(modules):
            if module.error:
                writer.writerow([stamp, module.name, "", "", "", f"Read failed: {module.error}"])
            elif not module.records:
                writer.writerow([stamp, module.name, "", "", "", "No stored DTCs"])
            for record in module.records:
                writer.writerow([
                    stamp, module.name, record.code, f"{record.status:02X}",
                    describe_status(record.status), describe_code(record.code, notes),
                ])
    return path


def read_dtc_log(path: Path) -> tuple[str, list[dict[str, str]]]:
    """Return the log's time stamp and its rows. Raises ValueError if the file is not a DTC log."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != DTC_LOG_COLUMNS:
            raise ValueError("not a DTC log")
        rows = list(reader)
    stamp = rows[0]["Time"] if rows else ""
    rows.sort(key=lambda row: row["Description"].startswith("Read failed"))
    return stamp, rows


def read_module_dtcs(link: DdeLink, address: int) -> list[DtcRecord]:
    if address != DDE_ADDRESS:
        try:
            link.request(bytes([START_COMMUNICATION]), target=address)
        except NegativeResponse:
            pass
    return parse_dtc_reply(link.request(READ_DTC_REQUEST, target=address))


POSITIVE_CLEAR_REPLY = 0x54


def check_clear_reply(reply: bytes) -> None:
    if not reply or reply[0] != POSITIVE_CLEAR_REPLY:
        raise CableError(f"unexpected clear reply {reply.hex(' ')}")


def clear_module_dtcs(link: DdeLink, address: int) -> None:
    if address != DDE_ADDRESS:
        try:
            link.request(bytes([START_COMMUNICATION]), target=address)
        except NegativeResponse:
            pass
    check_clear_reply(link.request(CLEAR_DTC_REQUEST, target=address))


def clear_dtcs(link: DdeLink, addresses: tuple[int, ...],
               progress: Callable[[int, int, str], None] | None = None) -> list[str]:
    names = dict(DTC_MODULES)
    failures = []
    for index, address in enumerate(addresses):
        if progress:
            progress(index, len(addresses), names.get(address, f"0x{address:02X}"))
        try:
            clear_module_dtcs(link, address)
        except (NegativeResponse, CableError) as exc:
            failures.append(f"0x{address:02X}: {exc}")
    if progress:
        progress(len(addresses), len(addresses), "")
    return failures


def order_for_display(modules: tuple[ModuleDtcs, ...]) -> tuple[ModuleDtcs, ...]:
    """Keep read order, but move modules whose read failed to the bottom."""
    return tuple(m for m in modules if not m.error) + tuple(m for m in modules if m.error)


def read_dtcs(link: DdeLink, addresses: tuple[int, ...],
              progress: Callable[[int, int, str], None] | None = None) -> tuple[ModuleDtcs, ...]:
    names = dict(DTC_MODULES)
    results = []
    for index, address in enumerate(addresses):
        name = names[address]
        if progress:
            progress(index, len(addresses), name)
        try:
            records = tuple(read_module_dtcs(link, address))
        except (CableError, ValueError) as exc:
            results.append(ModuleDtcs(name=name, address=address, error=str(exc)))
        else:
            results.append(ModuleDtcs(name=name, address=address, records=records))
    if progress:
        progress(len(addresses), len(addresses), "")
    return tuple(results)
