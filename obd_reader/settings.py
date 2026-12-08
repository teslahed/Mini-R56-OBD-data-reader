"""Settings remembered between runs, stored as JSON in the project folder."""

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

SETTINGS_PATH = Path(__file__).resolve().parent.parent / "settings.json"
DEFAULT_GEOMETRY = "1100x640"
GEOMETRY_PATTERN = re.compile(r"\d+x\d+([+-]\d+[+-]\d+)?")


@dataclass
class Settings:
    port: str = ""
    max_log_mb: float = 10.0
    graph_groups: list[list[int]] = field(default_factory=list)
    graph_window_s: float | None = 60.0
    gap_min: float | None = None
    gap_max: float | None = None
    geometry: str = DEFAULT_GEOMETRY
    dark_mode: bool = False


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_address(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _optional_number(value: object) -> float | None:
    return float(value) if _is_number(value) else None


def _load_groups(value: object) -> list[list[int]]:
    if not isinstance(value, list):
        return []
    seen: set[int] = set()
    groups: list[list[int]] = []
    for item in value:
        if not isinstance(item, list):
            continue
        group: list[int] = []
        for address in item:
            if _is_address(address) and address not in seen:
                seen.add(address)
                group.append(address)
        if group:
            groups.append(group)
    return groups


def load_settings(path: Path = SETTINGS_PATH) -> Settings:
    defaults = Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults
    if not isinstance(data, dict):
        return defaults
    port = data.get("port")
    max_mb = data.get("max_log_mb")
    window = data.get("graph_window_s", defaults.graph_window_s)
    geometry = data.get("geometry")
    return Settings(
        port=port if isinstance(port, str) else defaults.port,
        max_log_mb=float(max_mb) if _is_number(max_mb) else defaults.max_log_mb,
        graph_groups=_load_groups(data.get("graph_groups")),
        graph_window_s=float(window) if _is_number(window) else (None if window is None else defaults.graph_window_s),
        gap_min=_optional_number(data.get("gap_min")),
        gap_max=_optional_number(data.get("gap_max")),
        geometry=geometry if isinstance(geometry, str) and GEOMETRY_PATTERN.fullmatch(geometry) else defaults.geometry,
        dark_mode=data.get("dark_mode") is True,
    )


def save_settings(settings: Settings, path: Path = SETTINGS_PATH) -> None:
    path.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
