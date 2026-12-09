"""Turbo analysis on saved session logs: boost gap, steady-state filter, binned statistics,
intercooler efficiency, air-mass deviation and diagnostic summary."""

import bisect
from collections.abc import Sequence
from dataclasses import dataclass, field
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
ADDR_CHARGE_TEMP = 0x00AE
ADDR_INTAKE_TEMP = 0x000F
ADDR_AIR_MASS_DEV = 0x13E2
ADDR_EGR_POS = 0x0099
ADDR_PCR_BPA_RATIO = 0x189C
ADDR_FUEL_QTY = 0x00B5
ADDR_AIR_MASS_DES = 0x008D
ADDR_COOLANT_TEMP = 0x0005

TURBO_ADDRESSES = (
    ADDR_TARGET, ADDR_ACTUAL, ADDR_DUTY, ADDR_RPM, ADDR_TORQUE,
    ADDR_SPEED, ADDR_ACCEL_PEDAL, ADDR_BPA_DUTY, ADDR_ATMOS,
    ADDR_CHARGE_TEMP, ADDR_INTAKE_TEMP, ADDR_AIR_MASS_DEV,
    ADDR_EGR_POS, ADDR_PCR_BPA_RATIO, ADDR_FUEL_QTY, ADDR_AIR_MASS_DES,
    ADDR_COOLANT_TEMP,
)

STEADY_WINDOW_S = 10.0
STEADY_SPEED_KMH = 2.0
STEADY_RPM = 100.0
RPM_BIN = 250.0
TORQUE_BIN = 5.0
CHARGE_TEMP_BIN = 10.0
AIR_MASS_DEV_BIN = 50.0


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
    charge_temp: float | None = None
    intake_temp: float | None = None
    air_mass_dev: float | None = None
    egr_pos: float | None = None
    pcr_bpa_ratio: float | None = None
    fuel_qty: float | None = None
    air_mass_des: float | None = None
    atmos: float | None = None


@dataclass(frozen=True)
class BinStat:
    low: float
    high: float
    count: int
    mean_gap: float


@dataclass(frozen=True)
class TempBinStat:
    low: float
    high: float
    count: int
    mean_charge_temp: float
    mean_intake_temp: float
    mean_drop: float


@dataclass(frozen=True)
class DevBinStat:
    low: float
    high: float
    count: int
    mean_dev: float
    mean_abs_dev: float


@dataclass
class TurboDiagnostic:
    overall: str = ""
    boost: str = ""
    intercooler: str = ""
    air_mass: str = ""
    egr: str = ""
    actuator: str = ""
    stationary: str = ""
    items: list[str] = field(default_factory=list)


GAP_GOOD_HPA = 50.0
GAP_INVESTIGATE_HPA = 150.0
MIN_STEADY_SAMPLES = 10
INTERCOOLER_DROP_LOW_C = 15.0
INTERCOOLER_DROP_GOOD_C = 30.0
AIR_MASS_DEV_GOOD = 100.0
AIR_MASS_DEV_INVESTIGATE = 300.0
EGR_STUCK_THRESHOLD = 5.0
ACTUATOR_LAG_GOOD_S = 0.5
ACTUATOR_LAG_INVESTIGATE_S = 1.5

KOEO_PRESSURE_TOLERANCE_HPA = 30.0
IDLE_RPM_MIN = 600.0
IDLE_RPM_MAX = 1000.0
IDLE_BOOST_TOLERANCE_HPA = 50.0
FREE_REV_RPM_THRESHOLD = 2000.0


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
            charge_temp=values.get(ADDR_CHARGE_TEMP),
            intake_temp=values.get(ADDR_INTAKE_TEMP),
            air_mass_dev=values.get(ADDR_AIR_MASS_DEV),
            egr_pos=values.get(ADDR_EGR_POS),
            pcr_bpa_ratio=values.get(ADDR_PCR_BPA_RATIO),
            fuel_qty=values.get(ADDR_FUEL_QTY),
            air_mass_des=values.get(ADDR_AIR_MASS_DES),
            atmos=values.get(ADDR_ATMOS),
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


# --- Intercooler efficiency analysis ---

def intercooler_bins(samples: list[TurboSample], steady: bool = True) -> list[TempBinStat]:
    """Bin charge-air temperature drop (intake − charge) by RPM to assess intercooler health."""
    buckets: dict[int, tuple[list[float], list[float], list[float]]] = {}
    for sample in samples:
        if sample.steady != steady:
            continue
        if sample.rpm is None or sample.charge_temp is None or sample.intake_temp is None:
            continue
        drop = sample.intake_temp - sample.charge_temp
        index = int(sample.rpm // RPM_BIN)
        charges, intakes, drops = buckets.setdefault(index, ([], [], []))
        charges.append(sample.charge_temp)
        intakes.append(sample.intake_temp)
        drops.append(drop)
    return [
        TempBinStat(
            low=index * RPM_BIN, high=(index + 1) * RPM_BIN,
            count=len(drops),
            mean_charge_temp=sum(charges) / len(charges),
            mean_intake_temp=sum(intakes) / len(intakes),
            mean_drop=sum(drops) / len(drops),
        )
        for index, (charges, intakes, drops) in sorted(buckets.items())
    ]


def intercooler_status(stat: TempBinStat) -> str:
    if stat.count < MIN_STEADY_SAMPLES:
        return "Few samples"
    if stat.mean_drop >= INTERCOOLER_DROP_GOOD_C:
        return "Good"
    if stat.mean_drop >= INTERCOOLER_DROP_LOW_C:
        return "Borderline"
    return "Investigate"


# --- Air-mass deviation analysis ---

def air_mass_dev_bins(samples: list[TurboSample], steady: bool = True) -> list[DevBinStat]:
    """Bin air-mass controller deviation by RPM."""
    buckets: dict[int, tuple[list[float], list[float]]] = {}
    for sample in samples:
        if sample.steady != steady:
            continue
        if sample.rpm is None or sample.air_mass_dev is None:
            continue
        index = int(sample.rpm // RPM_BIN)
        devs, abs_devs = buckets.setdefault(index, ([], []))
        devs.append(sample.air_mass_dev)
        abs_devs.append(abs(sample.air_mass_dev))
    return [
        DevBinStat(
            low=index * RPM_BIN, high=(index + 1) * RPM_BIN,
            count=len(devs),
            mean_dev=sum(devs) / len(devs),
            mean_abs_dev=sum(abs_devs) / len(abs_devs),
        )
        for index, (devs, abs_devs) in sorted(buckets.items())
    ]


def air_mass_dev_status(stat: DevBinStat) -> str:
    if stat.count < MIN_STEADY_SAMPLES:
        return "Few samples"
    if stat.mean_abs_dev <= AIR_MASS_DEV_GOOD:
        return "Good"
    if stat.mean_abs_dev <= AIR_MASS_DEV_INVESTIGATE:
        return "Borderline"
    return "Investigate"


# --- Actuator lag analysis ---

def actuator_lag(samples: list[TurboSample]) -> float | None:
    """Estimate turbo response lag: time from a significant duty change to a corresponding boost change.

    Uses cross-correlation of duty changes and gap changes on transient samples.
    Returns the lag in seconds, or None if insufficient data."""
    trans = [s for s in samples if not s.steady and s.duty is not None]
    if len(trans) < 20:
        return None
    duty_deltas = [trans[i].duty - trans[i - 1].duty for i in range(1, len(trans))]
    gap_deltas = [trans[i].gap - trans[i - 1].gap for i in range(1, len(trans))]
    max_lag = min(30, len(duty_deltas) // 3)
    best_lag, best_corr = 0, 0.0
    for lag in range(max_lag):
        if lag >= len(gap_deltas):
            break
        corr = sum(duty_deltas[i] * gap_deltas[i + lag] for i in range(len(duty_deltas) - lag))
        if abs(corr) > abs(best_corr):
            best_corr = corr
            best_lag = lag
    if best_corr == 0:
        return None
    avg_interval = (trans[-1].time - trans[0].time) / max(1, len(trans) - 1)
    return best_lag * avg_interval


def actuator_lag_status(lag: float | None) -> str:
    if lag is None:
        return "Insufficient data"
    if lag <= ACTUATOR_LAG_GOOD_S:
        return "Good"
    if lag <= ACTUATOR_LAG_INVESTIGATE_S:
        return "Borderline"
    return "Investigate"


# --- Diagnostic summary ---

def evaluate_stationary(samples: list[TurboSample]) -> tuple[list[str], list[str]]:
    """Evaluate stationary and idle test routines:
    1. KOEO sensor plausibility (speed == 0, rpm == 0): actual boost vs atmospheric pressure.
    2. Warm idle baseline (speed == 0, 600 <= rpm <= 1000): boost vs atmos/target, EGR position, BPA duty.
    3. Free-rev response (speed == 0, transient rev >= 2000 rpm): check EGR closure and actuator duty swing.
    Returns (findings, issues) where findings are informational summaries and issues are flagged items.
    """
    findings: list[str] = []
    issues: list[str] = []

    # 1. KOEO (Key-On Engine-Off)
    koeo = [s for s in samples if s.speed == 0 and s.rpm == 0]
    if len(koeo) >= 5:
        atmos_vals = [s.atmos for s in koeo if s.atmos is not None]
        if atmos_vals:
            mean_atmos = sum(atmos_vals) / len(atmos_vals)
            actual_vals = [s.actual for s in koeo]
            mean_actual = sum(actual_vals) / len(actual_vals)
            diff = abs(mean_actual - mean_atmos)
            if diff <= KOEO_PRESSURE_TOLERANCE_HPA:
                findings.append(
                    f"KOEO plausibility normal: MAP {mean_actual:.0f} hPa matches atmospheric "
                    f"{mean_atmos:.0f} hPa (Δ {diff:.0f} hPa) over {len(koeo)} samples."
                )
            else:
                issue = (
                    f"KOEO MAP sensor plausibility failure: MAP reads {mean_actual:.0f} hPa but atmospheric is "
                    f"{mean_atmos:.0f} hPa (offset {diff:.0f} hPa > {KOEO_PRESSURE_TOLERANCE_HPA:.0f} hPa). "
                    "Check MAP sensor calibration or wiring."
                )
                findings.append(issue)
                issues.append(f"KOEO MAP offset: {issue}")
        else:
            findings.append(f"KOEO detected ({len(koeo)} samples), but atmospheric pressure (0x008B) was not logged.")

    # 2. Idle baseline (stationary, 600 <= rpm <= 1000)
    idle = [s for s in samples if s.speed == 0 and s.rpm is not None and IDLE_RPM_MIN <= s.rpm <= IDLE_RPM_MAX]
    if len(idle) >= 10:
        mean_rpm = sum(s.rpm for s in idle if s.rpm is not None) / len(idle)
        mean_boost = sum(s.actual for s in idle) / len(idle)
        atmos_vals = [s.atmos for s in idle if s.atmos is not None]
        ref_pressure = sum(atmos_vals) / len(atmos_vals) if atmos_vals else None

        idle_info = [f"Idle baseline ({len(idle)} samples, mean {mean_rpm:.0f} rpm): actual boost {mean_boost:.0f} hPa"]
        if ref_pressure is not None:
            boost_diff = abs(mean_boost - ref_pressure)
            idle_info.append(f"vs atmos {ref_pressure:.0f} hPa (Δ {boost_diff:.0f} hPa)")
            if boost_diff > IDLE_BOOST_TOLERANCE_HPA:
                issue = (
                    f"Idle boost anomaly: actual boost {mean_boost:.0f} hPa deviates from atmospheric "
                    f"{ref_pressure:.0f} hPa by {boost_diff:.0f} hPa at idle."
                )
                issues.append(f"Idle boost: {issue}")

        duties = [s.duty for s in idle if s.duty is not None]
        if duties:
            mean_duty = sum(duties) / len(duties)
            idle_info.append(f"actuator duty {mean_duty:.1f}%")

        egrs = [s.egr_pos for s in idle if s.egr_pos is not None]
        if egrs:
            mean_egr = sum(egrs) / len(egrs)
            idle_info.append(f"EGR {mean_egr:.1f}%")

        findings.append(", ".join(idle_info) + ".")

    # 3. Free-rev response (stationary speed == 0, rpm revved >= FREE_REV_RPM_THRESHOLD)
    free_rev = [s for s in samples if s.speed == 0 and s.rpm is not None and s.rpm >= FREE_REV_RPM_THRESHOLD]
    if free_rev:
        max_rev_rpm = max(s.rpm for s in free_rev if s.rpm is not None)
        egrs_rev = [s.egr_pos for s in free_rev if s.egr_pos is not None]
        duties_rev = [s.duty for s in free_rev if s.duty is not None]
        rev_info = [f"Free-rev test ({len(free_rev)} samples, peak {max_rev_rpm:.0f} rpm):"]
        if egrs_rev:
            min_egr_rev = min(egrs_rev)
            rev_info.append(f"EGR closed to {min_egr_rev:.1f}%")
            if min_egr_rev > 15.0:
                issue = (
                    f"Free-rev EGR did not close sufficiently: minimum position was {min_egr_rev:.1f}% "
                    f"at {max_rev_rpm:.0f} rpm (expected < 15%)."
                )
                issues.append(f"Free-rev EGR: {issue}")
        if duties_rev:
            duty_range = max(duties_rev) - min(duties_rev)
            rev_info.append(f"actuator duty swing {duty_range:.1f}%")
        findings.append(" ".join(rev_info) + ".")

    return findings, issues


def evaluate_stationary_text(samples: list[TurboSample]) -> str:
    findings, _ = evaluate_stationary(samples)
    if not findings:
        return "No stationary or idle test data identified in this recording (speed = 0 km/h)."
    return "\n".join(f"• {f}" for f in findings)


def diagnose(samples: list[TurboSample]) -> TurboDiagnostic:
    """Produce a plain-English diagnostic summary from turbo log samples."""
    diag = TurboDiagnostic()
    if not samples:
        diag.overall = "No turbo data available for analysis."
        return diag

    steady_samples = [s for s in samples if s.steady]
    total = len(samples)
    steady_count = len(steady_samples)

    # Boost assessment
    gap_bins = gap_by_rpm(samples)
    worst = max(gap_bins, key=lambda b: abs(b.mean_gap), default=None)
    if worst is not None and worst.count >= MIN_STEADY_SAMPLES:
        status = gap_status(worst)
        direction = "under" if worst.mean_gap > 0 else "over"
        diag.boost = (
            f"Boost {status.lower()}: mean gap {worst.mean_gap:+.0f} hPa ({direction} target) "
            f"at {worst.low:.0f}–{worst.high:.0f} rpm ({worst.count} steady samples)."
        )
        if status != "Good":
            diag.items.append(f"Boost deviation: {diag.boost}")
    elif worst is not None:
        diag.boost = f"Not enough steady samples for boost assessment (need ≥{MIN_STEADY_SAMPLES} per bin)."
    else:
        diag.boost = "No boost gap data available."

    # Intercooler assessment
    ic_bins = intercooler_bins(samples)
    if ic_bins:
        worst_ic = min(ic_bins, key=lambda b: b.mean_drop)
        ic_status = intercooler_status(worst_ic)
        diag.intercooler = (
            f"Intercooler {ic_status.lower()}: mean temp drop {worst_ic.mean_drop:.0f}°C "
            f"(intake {worst_ic.mean_intake_temp:.0f}°C → charge {worst_ic.mean_charge_temp:.0f}°C) "
            f"at {worst_ic.low:.0f}–{worst_ic.high:.0f} rpm ({worst_ic.count} samples)."
        )
        if ic_status != "Good":
            diag.items.append(f"Intercooler: {diag.intercooler}")
    else:
        diag.intercooler = "No charge-air temperature data. Enable the turbo set and log intake/charge temp PIDs."

    # Air-mass deviation assessment
    dev_bins = air_mass_dev_bins(samples)
    if dev_bins:
        worst_dev = max(dev_bins, key=lambda b: b.mean_abs_dev)
        dev_status = air_mass_dev_status(worst_dev)
        diag.air_mass = (
            f"Air-mass deviation {dev_status.lower()}: mean |dev| {worst_dev.mean_abs_dev:.0f} mg/Hub "
            f"at {worst_dev.low:.0f}–{worst_dev.high:.0f} rpm ({worst_dev.count} samples)."
        )
        if dev_status != "Good":
            diag.items.append(f"Air-mass: {diag.air_mass}")
    else:
        diag.air_mass = "No air-mass deviation data. Enable the turbo set and log AirCtl_mGvnrDvt."

    # EGR assessment
    egr_samples = [s for s in steady_samples if s.egr_pos is not None]
    if egr_samples:
        egr_mean = sum(s.egr_pos for s in egr_samples) / len(egr_samples)
        egr_min = min(s.egr_pos for s in egr_samples)
        egr_max = max(s.egr_pos for s in egr_samples)
        egr_range = egr_max - egr_min
        if egr_range < EGR_STUCK_THRESHOLD and egr_mean > 50:
            diag.egr = (
                f"EGR appears stuck open: mean {egr_mean:.0f}%, range only {egr_range:.1f}% "
                f"over {len(egr_samples)} steady samples. This will reduce boost."
            )
            diag.items.append(f"EGR: {diag.egr}")
        elif egr_range < EGR_STUCK_THRESHOLD and egr_mean < 5:
            diag.egr = (
                f"EGR appears stuck closed: mean {egr_mean:.0f}%, range only {egr_range:.1f}% "
                f"over {len(egr_samples)} steady samples."
            )
            diag.items.append(f"EGR: {diag.egr}")
        else:
            diag.egr = (
                f"EGR operating normally: mean {egr_mean:.0f}%, range {egr_range:.0f}% "
                f"over {len(egr_samples)} steady samples."
            )
    else:
        diag.egr = "No EGR position data. Enable the turbo set and log EGRCD_rOut."

    # Actuator lag assessment
    lag = actuator_lag(samples)
    lag_status = actuator_lag_status(lag)
    if lag is not None:
        diag.actuator = f"Turbo actuator response lag: {lag:.2f} s — {lag_status.lower()}."
        if lag_status != "Good":
            diag.items.append(f"Actuator lag: {diag.actuator}")
    else:
        diag.actuator = "Insufficient transient data for actuator lag analysis."

    # Stationary / idle diagnostics
    stat_findings, stat_issues = evaluate_stationary(samples)
    if stat_findings:
        diag.stationary = " | ".join(stat_findings)
        diag.items.extend(stat_issues)

    # Overall
    if not diag.items:
        diag.overall = (
            f"Turbo system appears healthy. {steady_count} steady of {total} samples analysed. "
            f"No significant issues detected."
        )
    else:
        diag.overall = (
            f"{len(diag.items)} potential issue(s) found in {steady_count} steady of {total} samples. "
            f"See details below."
        )

    return diag
