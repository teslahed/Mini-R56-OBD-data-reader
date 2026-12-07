"""DDE RAM variables: identified (named and scaled) or unidentified (raw address only).

variables.csv columns: address, length, name, label, unit, scale, bias, decimals, gauge_min, gauge_max,
poll, verified, notes. An empty name marks the variable as unidentified. A non-empty label overrides
the displayed name.
"""

import csv
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "variables.csv"
COLUMNS = ["address", "length", "name", "label", "unit", "scale", "bias", "decimals", "gauge_min", "gauge_max",
           "poll", "verified", "notes"]


def format_range(lo: float | None, hi: float | None) -> str:
    """Compact text for a range box: "0-8000", "auto" when unset."""
    if lo is None or hi is None:
        return "auto"
    return f"{lo:g}-{hi:g}"


def parse_range(lo_text: str, hi_text: str) -> tuple[float | None, float | None]:
    """Parse range dialog input. Both blank = automatic (None, None). Raises ValueError."""
    lo = None if lo_text.strip() == "" else float(lo_text)
    hi = None if hi_text.strip() == "" else float(hi_text)
    if lo is not None and hi is not None and hi <= lo:
        raise ValueError("Maximum must be greater than minimum.")
    return lo, hi


@dataclass(frozen=True)
class Variable:
    address: int
    length: int = 2
    name: str = ""
    label: str = ""
    unit: str = ""
    scale: float = 1.0
    bias: float = 0.0
    decimals: int = 1
    gauge_min: float | None = None
    gauge_max: float | None = None
    poll: bool = False
    verified: bool = False
    notes: str = ""

    @property
    def identified(self) -> bool:
        return bool(self.name)

    @property
    def display_name(self) -> str:
        return self.label or self.name

    @property
    def address_label(self) -> str:
        return f"0x{self.address:04X}"

    def matches(self, query: str) -> bool:
        haystack = " ".join((self.display_name, self.name, self.address_label, self.unit)).casefold()
        return all(term in haystack for term in query.casefold().split())

    def decode(self, raw: bytes) -> float:
        return int.from_bytes(raw, "big") * self.scale + self.bias

    def format_value(self, raw: bytes) -> str:
        if not self.identified:
            return str(int.from_bytes(raw, "big"))
        return f"{self.decode(raw):.{self.decimals}f}"

    def column_label(self) -> str:
        if not self.identified:
            return f"Unidentified {self.address_label} (raw)"
        unit = f" [{self.unit}]" if self.unit else ""
        return f"{self.display_name}{unit} ({self.address_label})"


def _optional_float(text: str | None) -> float | None:
    text = (text or "").strip()
    return float(text) if text else None


def _format_optional(value: float | None) -> str:
    return "" if value is None else f"{value:.10g}"


def _read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _parse_row(row: dict[str, str]) -> Variable:
    return Variable(
        address=int(row["address"], 16),
        length=int(row["length"]),
        name=row["name"].strip(),
        label=row["label"].strip(),
        unit=row["unit"].strip(),
        scale=float(row["scale"]),
        bias=float(row["bias"]),
        decimals=int(row["decimals"]),
        gauge_min=_optional_float(row.get("gauge_min")),
        gauge_max=_optional_float(row.get("gauge_max")),
        poll=row["poll"].strip().lower() == "yes",
        verified=row["verified"].strip().lower() == "yes",
        notes=row["notes"].strip(),
    )


def load_variables(path: Path = DEFAULT_PATH) -> list[Variable]:
    return [_parse_row(row) for row in _read_rows(path)]


def _encode_row(v: Variable) -> list[str]:
    return [
        v.address_label.lower(), str(v.length), v.name, v.label, v.unit, f"{v.scale:.6f}", f"{v.bias:.6f}",
        str(v.decimals), _format_optional(v.gauge_min), _format_optional(v.gauge_max),
        "yes" if v.poll else "no", "yes" if v.verified else "no", v.notes,
    ]


def _merge_row(cells: list[str], old: Variable, new: Variable) -> list[str]:
    """Each field keeps its original text unless its value changed."""
    encoded = _encode_row(new)
    return [
        cell if field == "address" or getattr(old, field) == getattr(new, field) else fresh
        for field, cell, fresh in zip(COLUMNS, cells, encoded)
    ]


def save_variables(variables: list[Variable], path: Path = DEFAULT_PATH) -> None:
    """Fields whose values did not change keep their original file text."""
    original = {}
    for row in _read_rows(path):
        parsed = _parse_row(row)
        original[parsed.address] = ([row.get(column, "") for column in COLUMNS], parsed)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(COLUMNS)
        for v in sorted(variables, key=lambda var: var.address):
            kept = original.get(v.address)
            writer.writerow(_encode_row(v) if kept is None else _merge_row(kept[0], kept[1], v))
