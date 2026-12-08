"""Turbo analysis on saved session logs: boost gap, steady-state filter and binned statistics."""

import bisect
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .playback import Playback, Recording, load_recording
from .series import Series

ADDR_TARGET = 0x00C6
ADDR_ACTUAL = 0x0091
ADDR_DUTY = 0x189E
ADDR_RPM = 0x009E
ADDR_TORQUE = 0x0004
ADDR_SPEED = 0x000D
GAP_KEY = -1
ADDR_ACCEL_PEDAL = 0x0086
ADDR_BPA_DUTY = 0x008F
ADDR_ATMOS = 0x008B

TURBO_ADDRESSES = (
    ADDR_TARGET, ADDR_ACTUAL, ADDR_DUTY, ADDR_RPM, ADDR_TORQUE,
    ADDR_SPEED, ADDR_ACCEL_PEDAL, ADDR_BPA_DUTY, ADDR_ATMOS,
)

STEADY_WINDOW_S = 10.0
STEADY_SPEED_KMH = 2.0
STEADY_RPM = 100.0
RPM_BIN = 250.0
TORQUE_BIN = 5.0


@dataclass(frozen=True)
class TurboSample:
    time: float
    target: float
    actual: float
    gap: float
    duty: float | None
    rpm: float | None
    torque: float | None
    speed: float | None
    steady: bool


@dataclass(frozen=True)
class BinStat:
    low: float
    high: float
    count: int
    mean_gap: float


GAP_GOOD_HPA = 50.0
GAP_INVESTIGATE_HPA = 150.0
MIN_STEADY_SAMPLES = 10


def gap_status(stat: BinStat) -> str:
    if stat.count < MIN_STEADY_SAMPLES:
        return "Few samples"
    magnitude = abs(stat.mean_gap)
    if magnitude <= GAP_GOOD_HPA:
        return "Good"
    if magnitude <= GAP_INVESTIGATE_HPA:
        return "Borderline"
    return "Investigate"


def load_turbo_samples(path: Path) -> list[TurboSample]:
    return turbo_samples(load_recording(path))


def replay_series(recording: Recording, addresses: Sequence[int]) -> dict[int, Series]:
    """Series for the given addresses from a log, plus GAP_KEY (target minus actual) when both are logged."""
    playback = Playback(recording)
    series = {address: playback.series(address) for address in addresses}
    series = {address: found for address, found in series.items() if found is not None}
    target, actual = series.get(ADDR_TARGET), series.get(ADDR_ACTUAL)
    if target is not None and actual is not None:
        actual_at = dict(zip(actual.times, actual.values))
        gap = Series(max_samples=len(recording.rows))
        for time, value in zip(target.times, target.values):
            if time in actual_at:
                gap.append(time, value - actual_at[time])
        series[GAP_KEY] = gap
    return series


def turbo_samples(recording: Recording) -> list[TurboSample]:
    rows = _numeric_rows(recording)
    steady = _steady_flags(rows)
    samples: list[TurboSample] = []
    for (time, values), is_steady in zip(rows, steady):
        if ADDR_TARGET not in values or ADDR_ACTUAL not in values:
            continue
        target = values[ADDR_TARGET]
        actual = values[ADDR_ACTUAL]
        samples.append(TurboSample(
            time=time,
            target=target,
            actual=actual,
            gap=target - actual,
            duty=values.get(ADDR_DUTY),
            rpm=values.get(ADDR_RPM),
            torque=values.get(ADDR_TORQUE),
            speed=values.get(ADDR_SPEED),
            steady=is_steady,
        ))
    return samples


def _numeric_rows(recording: Recording) -> list[tuple[float, dict[int, float]]]:
    wanted = {address: column for address, column in recording.columns.items() if address in TURBO_ADDRESSES}
    result = []
    for time, row in zip(recording.times, recording.rows):
        values: dict[int, float] = {}
        for address, column in wanted.items():
            try:
                values[address] = float(row[column])
            except ValueError:
                continue
        result.append((time, values))
    return result


def _steady_flags(rows: list[tuple[float, dict[int, float]]]) -> list[bool]:
    times = [time for time, _ in rows]
    half = STEADY_WINDOW_S / 2
    flags = []
    for time, _ in rows:
        if time - half < times[0] or time + half > times[-1]:
            flags.append(False)
            continue
        low = bisect.bisect_left(times, time - half)
        high = bisect.bisect_right(times, time + half)
        flags.append(_is_steady([values for _, values in rows[low:high]]))
    return flags


def _is_steady(window: list[dict[int, float]]) -> bool:
    for address, tolerance in ((ADDR_SPEED, STEADY_SPEED_KMH), (ADDR_RPM, STEADY_RPM)):
        values = [row[address] for row in window if address in row]
        if not values or max(values) - min(values) > tolerance:
            return False
    return True


def bin_gap(samples: list[TurboSample], key: str, width: float, steady: bool = True) -> list[BinStat]:
    buckets: dict[int, list[float]] = {}
    for sample in samples:
        if sample.steady != steady:
            continue
        axis = getattr(sample, key)
        if axis is None:
            continue
        buckets.setdefault(int(axis // width), []).append(sample.gap)
    return [
        BinStat(low=index * width, high=(index + 1) * width, count=len(gaps), mean_gap=sum(gaps) / len(gaps))
        for index, gaps in sorted(buckets.items())
    ]


def gap_by_rpm(samples: list[TurboSample], steady: bool = True) -> list[BinStat]:
    return bin_gap(samples, "rpm", RPM_BIN, steady)


def gap_by_torque(samples: list[TurboSample], steady: bool = True) -> list[BinStat]:
    return bin_gap(samples, "torque", TORQUE_BIN, steady)
