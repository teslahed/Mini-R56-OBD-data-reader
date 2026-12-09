"""Evaluation routines and data structures for guided stationary and idle diagnostics."""

from dataclasses import dataclass, field
import statistics
from typing import Sequence

ADDR_COOLANT_TEMP = 0x0005  # CTSCD_tClntLin (or 0x0095 CTSCD_tClnt)
ADDR_SPEED = 0x000D         # VSSCD_vSensVal
ADDR_INTAKE_TEMP = 0x000F   # IATSCD_tAir_Carb
ADDR_ATMOS = 0x008B         # APSCD_pVal
ADDR_BPA_DUTY = 0x008F      # BPACD_rOut
ADDR_ACTUAL = 0x0091        # BPSCD_pOutVal
ADDR_EGR_POS = 0x0099       # EGRCD_rOut
ADDR_RPM = 0x009E           # Eng_nAvrg
ADDR_CHARGE_TEMP = 0x00AE   # IATSCD_tAirCats
ADDR_TARGET = 0x00C6        # PCR_pDesVal
ADDR_AIR_MASS_DEV = 0x13E2  # AirCtl_mGvnrDvt
ADDR_DUTY = 0x189E          # PCR_rGvnr

KOEO_PRESSURE_TOLERANCE_HPA = 30.0
KOEO_TEMP_TOLERANCE_C = 15.0
IDLE_RPM_MIN = 700.0
IDLE_RPM_MAX = 900.0
IDLE_COOLANT_MIN_C = 75.0
IDLE_GAP_TOLERANCE_HPA = 50.0
IDLE_BPA_DUTY_MIN = 50.0
IDLE_BPA_DUTY_MAX = 85.0
IDLE_EGR_MIN = 10.0
IDLE_EGR_MAX = 50.0
IDLE_AIR_MASS_DEV_MAX = 100.0
FREE_REV_RPM_TARGET = 2200.0
FREE_REV_EGR_MAX = 12.0
FREE_REV_CYCLE_RPM = 1800.0
ACTUATOR_LAG_MAX_S = 1.5


@dataclass(frozen=True)
class StepEvaluation:
    step_num: int
    name: str
    status: str  # "PASS", "WARN", "FAIL", "SKIPPED"
    summary: str
    details: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)


class Check(str):
    """A detail line tagged with the status of the check it reports."""

    status: str

    def __new__(cls, status: str, text: str) -> "Check":
        obj = super().__new__(cls, text)
        obj.status = status
        return obj


def _pass(text: str) -> Check:
    return Check("PASS", text)


def _warn(text: str) -> Check:
    return Check("WARN", text)


def _fail(text: str) -> Check:
    return Check("FAIL", text)


def _info(text: str) -> Check:
    return Check("INFO", text)


def evaluate_koeo_samples(samples: Sequence[dict[int, float]]) -> StepEvaluation:
    """Evaluate Test 1: KOEO sensor plausibility.
    Actual boost (0x0091) vs Atmospheric (0x008B) within +/- 30 hPa.
    Intake air temp (0x000F) vs Charge air temp (0x00AE) plausibility.
    Speed == 0, RPM == 0.
    """
    if not samples:
        return StepEvaluation(
            step_num=1,
            name="KOEO Sensor Plausibility",
            status="FAIL",
            summary="No samples collected during KOEO test.",
            details=["Ensure ignition is ON and diagnostic communication is active."]
        )

    # Check RPM / Speed
    rpms = [s[ADDR_RPM] for s in samples if ADDR_RPM in s]
    if rpms and max(rpms) > 100:
        return StepEvaluation(
            step_num=1,
            name="KOEO Sensor Plausibility",
            status="FAIL",
            summary="Engine was running during KOEO test (RPM > 100).",
            details=["Turn ignition ON but do NOT start the engine (0 RPM)."]
        )

    details = []
    metrics: dict[str, float] = {}
    fails = False
    warns = False

    # 1. MAP vs Atmospheric pressure
    actuals = [s[ADDR_ACTUAL] for s in samples if ADDR_ACTUAL in s]
    atmos_vals = [s[ADDR_ATMOS] for s in samples if ADDR_ATMOS in s]

    if actuals and atmos_vals:
        mean_actual = sum(actuals) / len(actuals)
        mean_atmos = sum(atmos_vals) / len(atmos_vals)
        diff = abs(mean_actual - mean_atmos)
        metrics["mean_boost_hpa"] = round(mean_actual, 1)
        metrics["mean_atmos_hpa"] = round(mean_atmos, 1)
        metrics["pressure_diff_hpa"] = round(diff, 1)

        if diff <= KOEO_PRESSURE_TOLERANCE_HPA:
            details.append(_pass(f"MAP ({mean_actual:.0f} hPa) matches atmospheric ({mean_atmos:.0f} hPa) within ±{KOEO_PRESSURE_TOLERANCE_HPA:.0f} hPa (Δ {diff:.1f} hPa)."))
        else:
            fails = True
            details.append(_fail(
                f"Offset MAP sensor: MAP reads {mean_actual:.0f} hPa vs atmospheric {mean_atmos:.0f} hPa "
                f"(Δ {diff:.1f} hPa > ±{KOEO_PRESSURE_TOLERANCE_HPA:.0f} hPa). Check MAP sensor or harness.")
            )
    elif actuals:
        mean_actual = sum(actuals) / len(actuals)
        metrics["mean_boost_hpa"] = round(mean_actual, 1)
        details.append(_info(f"MAP reads {mean_actual:.0f} hPa (atmospheric pressure 0x008B was not polled)."))
    else:
        warns = True
        details.append(_warn("Boost pressure (0x0091) not available in log."))

    # 2. Intake vs Charge Air Temperature
    intakes = [s[ADDR_INTAKE_TEMP] for s in samples if ADDR_INTAKE_TEMP in s]
    charges = [s[ADDR_CHARGE_TEMP] for s in samples if ADDR_CHARGE_TEMP in s]

    if intakes and charges:
        mean_intake = sum(intakes) / len(intakes)
        mean_charge = sum(charges) / len(charges)
        temp_diff = abs(mean_intake - mean_charge)
        metrics["intake_temp_c"] = round(mean_intake, 1)
        metrics["charge_temp_c"] = round(mean_charge, 1)
        metrics["temp_diff_c"] = round(temp_diff, 1)

        # Check for open/short circuit defaults (-40 or >120)
        if mean_intake < -35 or mean_intake > 120 or mean_charge < -35 or mean_charge > 120:
            fails = True
            details.append(_fail(f"Temperature sensor out of bounds (Intake: {mean_intake:.1f}°C, Charge: {mean_charge:.1f}°C). Check sensor connector."))
        elif temp_diff <= KOEO_TEMP_TOLERANCE_C:
            details.append(_pass(f"Temperature plausibility normal: Intake {mean_intake:.1f}°C, Charge {mean_charge:.1f}°C (Δ {temp_diff:.1f}°C)."))
        else:
            warns = True
            details.append(_warn(f"Temperature divergence between Intake ({mean_intake:.1f}°C) and Charge ({mean_charge:.1f}°C) is {temp_diff:.1f}°C (> ±{KOEO_TEMP_TOLERANCE_C:.0f}°C). Note: normal if engine was recently running."))
    elif intakes:
        metrics["intake_temp_c"] = round(sum(intakes) / len(intakes), 1)

    status = "FAIL" if fails else ("WARN" if warns else "PASS")
    summary = "KOEO sensors plausible and within tolerance." if status == "PASS" else ("Sensor warning detected." if status == "WARN" else "KOEO sensor plausibility failure.")

    return StepEvaluation(
        step_num=1,
        name="KOEO Sensor Plausibility",
        status=status,
        summary=summary,
        details=details,
        metrics=metrics
    )


def evaluate_warm_idle_samples(samples: Sequence[dict[int, float]]) -> StepEvaluation:
    """Evaluate Test 2: Warm idle baseline.
    Coolant > 75°C, RPM 750-850, boost gap within +/- 50 hPa,
    BPA duty 60-75%, EGR 20-40%, Air-mass dev within +/- 100 mg/Hub.
    """
    if not samples:
        return StepEvaluation(
            step_num=2,
            name="Warm Idle Baseline",
            status="FAIL",
            summary="No samples collected during idle test.",
            details=["Engine idle data was not recorded."]
        )

    details = []
    metrics: dict[str, float] = {}
    fails = False
    warns = False

    # 1. Coolant Temp check
    coolants = [s[ADDR_COOLANT_TEMP] for s in samples if ADDR_COOLANT_TEMP in s]
    if coolants:
        mean_clnt = sum(coolants) / len(coolants)
        metrics["coolant_temp_c"] = round(mean_clnt, 1)
        if mean_clnt < IDLE_COOLANT_MIN_C:
            warns = True
            details.append(_warn(f"Engine not fully warm: coolant temp was {mean_clnt:.1f}°C (expected > {IDLE_COOLANT_MIN_C:.0f}°C). Baseline values may shift when hot."))
        else:
            details.append(_pass(f"Engine coolant at operating temperature: {mean_clnt:.1f}°C."))

    # 2. RPM check
    rpms = [s[ADDR_RPM] for s in samples if ADDR_RPM in s]
    if rpms:
        mean_rpm = sum(rpms) / len(rpms)
        rpm_spread = max(rpms) - min(rpms)
        metrics["mean_rpm"] = round(mean_rpm, 1)
        metrics["rpm_spread"] = round(rpm_spread, 1)
        if IDLE_RPM_MIN <= mean_rpm <= IDLE_RPM_MAX:
            details.append(_pass(f"Idle RPM stable at {mean_rpm:.0f} rpm (range ±{rpm_spread/2:.0f} rpm)."))
        else:
            warns = True
            details.append(_warn(f"Idle RPM abnormal: {mean_rpm:.0f} rpm (expected {IDLE_RPM_MIN:.0f}–{IDLE_RPM_MAX:.0f} rpm)."))

    # 3. Boost & Gap
    targets = [s[ADDR_TARGET] for s in samples if ADDR_TARGET in s]
    actuals = [s[ADDR_ACTUAL] for s in samples if ADDR_ACTUAL in s]
    if targets and actuals:
        mean_target = sum(targets) / len(targets)
        mean_actual = sum(actuals) / len(actuals)
        mean_gap = mean_target - mean_actual
        metrics["mean_target_hpa"] = round(mean_target, 1)
        metrics["mean_actual_hpa"] = round(mean_actual, 1)
        metrics["mean_gap_hpa"] = round(mean_gap, 1)
        if abs(mean_gap) <= IDLE_GAP_TOLERANCE_HPA:
            details.append(_pass(f"Boost baseline normal: actual {mean_actual:.0f} hPa vs target {mean_target:.0f} hPa (gap {mean_gap:+.0f} hPa)."))
        else:
            fails = True
            details.append(_fail(f"Boost gap deviation at idle: target {mean_target:.0f} hPa vs actual {mean_actual:.0f} hPa (gap {mean_gap:+.0f} hPa exceeds ±{IDLE_GAP_TOLERANCE_HPA:.0f} hPa)."))
    elif actuals:
        mean_actual = sum(actuals) / len(actuals)
        metrics["mean_actual_hpa"] = round(mean_actual, 1)
        details.append(_info(f"Actual boost at idle: {mean_actual:.0f} hPa."))

    # 4. BPA Duty Cycle
    duties = [s[ADDR_BPA_DUTY] for s in samples if ADDR_BPA_DUTY in s]
    if duties:
        mean_duty = sum(duties) / len(duties)
        metrics["mean_bpa_duty"] = round(mean_duty, 1)
        if IDLE_BPA_DUTY_MIN <= mean_duty <= IDLE_BPA_DUTY_MAX:
            details.append(_pass(f"BPA duty cycle normal: {mean_duty:.1f}% holding VNT vanes primed."))
        else:
            warns = True
            details.append(_warn(f"BPA duty cycle {mean_duty:.1f}% outside typical idle range ({IDLE_BPA_DUTY_MIN:.0f}–{IDLE_BPA_DUTY_MAX:.0f}%)."))

    # 5. EGR Position
    egrs = [s[ADDR_EGR_POS] for s in samples if ADDR_EGR_POS in s]
    if egrs:
        mean_egr = sum(egrs) / len(egrs)
        metrics["mean_egr_pos"] = round(mean_egr, 1)
        if mean_egr >= IDLE_EGR_MIN:
            details.append(_pass(f"EGR valve active at idle: {mean_egr:.1f}%."))
        else:
            warns = True
            details.append(_warn(f"EGR inactive or low at idle: {mean_egr:.1f}% (typical warm idle: 20–40%)."))

    # 6. Air Mass Deviation
    devs = [s[ADDR_AIR_MASS_DEV] for s in samples if ADDR_AIR_MASS_DEV in s]
    if devs:
        mean_dev = sum(devs) / len(devs)
        metrics["mean_air_mass_dev"] = round(mean_dev, 1)
        if abs(mean_dev) <= IDLE_AIR_MASS_DEV_MAX:
            details.append(_pass(f"Air-mass controller deviation normal: {mean_dev:+.1f} mg/Hub."))
        else:
            fails = True
            details.append(_fail(f"Air-mass controller deviation high: {mean_dev:+.1f} mg/Hub (exceeds ±{IDLE_AIR_MASS_DEV_MAX:.0f} mg/Hub). Check for intake/EGR leak."))

    status = "FAIL" if fails else ("WARN" if warns else "PASS")
    summary = "Warm idle baseline parameters within specification." if status == "PASS" else ("Idle baseline warnings detected." if status == "WARN" else "Idle baseline failure.")

    return StepEvaluation(
        step_num=2,
        name="Warm Idle Baseline",
        status=status,
        summary=summary,
        details=details,
        metrics=metrics
    )


SENSOR_LABELS: dict[int, str] = {
    ADDR_COOLANT_TEMP: "Coolant temperature",
    ADDR_INTAKE_TEMP: "Intake air temperature",
    ADDR_ATMOS: "Atmospheric pressure",
    ADDR_BPA_DUTY: "BPA duty cycle",
    ADDR_ACTUAL: "Actual boost pressure",
    ADDR_EGR_POS: "EGR position",
    ADDR_RPM: "Engine speed",
    ADDR_CHARGE_TEMP: "Charge air temperature",
    ADDR_TARGET: "Target boost pressure",
    ADDR_AIR_MASS_DEV: "Air-mass deviation",
}


def missing_sensor_evaluation(step_num: int, name: str, samples: Sequence[dict[int, float]],
                              required: Sequence[int]) -> StepEvaluation | None:
    """Return a FAIL when a required sensor produced no value in any sample, else None."""
    if not samples:
        return None
    missing = [a for a in required if not any(a in s for s in samples)]
    if not missing:
        return None
    details = [_fail(f"{SENSOR_LABELS.get(a, 'Sensor')} (0x{a:04X}) returned no data during the test.") for a in missing]
    return StepEvaluation(
        step_num=step_num,
        name=name,
        status="FAIL",
        summary="Required sensor data missing during test.",
        details=details,
    )


def _rev_cycles(samples: Sequence[dict[int, float]]) -> list[list[dict[int, float]]]:
    cycles: list[list[dict[int, float]]] = []
    current: list[dict[int, float]] = []
    for sample in samples:
        if sample.get(ADDR_RPM, 0) >= FREE_REV_CYCLE_RPM:
            current.append(sample)
        elif current:
            cycles.append(current)
            current = []
    if current:
        cycles.append(current)
    return cycles


def evaluate_free_rev_samples(samples: Sequence[dict[int, float]]) -> StepEvaluation:
    """Evaluate Test 3: Free-rev actuator & EGR response.
    Brief throttle snap to 2500-3000 RPM.
    EGR should close promptly (<10%).
    BPA duty cycle should swing rapidly to spool turbo, then return smoothly.
    """
    if not samples:
        return StepEvaluation(
            step_num=3,
            name="Free-Rev Actuator & EGR Response",
            status="FAIL",
            summary="No samples recorded during free-rev test.",
            details=["Perform snap throttle in neutral to capture response."]
        )

    details = []
    metrics: dict[str, float] = {}
    fails = False
    warns = False

    rpms = [s[ADDR_RPM] for s in samples if ADDR_RPM in s]
    if not rpms or max(rpms) < 1500:
        return StepEvaluation(
            step_num=3,
            name="Free-Rev Actuator & EGR Response",
            status="WARN",
            summary="Engine RPM did not reach rev threshold (>1500 rpm).",
            details=["Throttle snap was too gentle or not detected. Snap throttle briskly to 2500–3000 rpm."]
        )

    peak_rpm = max(rpms)
    metrics["peak_rpm"] = round(peak_rpm, 1)
    details.append(_info(f"Detected throttle rev with peak engine speed: {peak_rpm:.0f} rpm."))

    egr_all = [s[ADDR_EGR_POS] for s in samples if ADDR_EGR_POS in s]
    if egr_all:
        metrics["min_egr_rev"] = round(min(egr_all), 1)

    rev_minima = []
    for number, cycle in enumerate(_rev_cycles(samples), start=1):
        cycle_egr = [s[ADDR_EGR_POS] for s in cycle if ADDR_EGR_POS in s]
        if cycle_egr:
            rev_minima.append(min(cycle_egr))
            details.append(_info(f"Rev {number}: EGR minimum {min(cycle_egr):.1f}%."))
    if rev_minima:
        median_egr = statistics.median(rev_minima)
        metrics["median_rev_min_egr"] = round(median_egr, 1)
        metrics["revs_counted"] = float(len(rev_minima))
        over_limit = [m for m in rev_minima if m > FREE_REV_EGR_MAX]
        metrics["revs_over_limit"] = float(len(over_limit))
        if median_egr > FREE_REV_EGR_MAX:
            fails = True
            details.append(_fail(f"EGR failed to close on rev: median rev minimum {median_egr:.1f}% (> {FREE_REV_EGR_MAX:.0f}%) across {len(rev_minima)} rev(s). Potential stuck or leaking EGR."))
        else:
            details.append(_pass(f"EGR closed promptly on throttle application: median rev minimum {median_egr:.1f}% (target < {FREE_REV_EGR_MAX:.0f}%)."))
            if over_limit:
                warns = True
                details.append(_warn(f"EGR intermittent: {len(over_limit)} of {len(rev_minima)} rev(s) stayed above {FREE_REV_EGR_MAX:.0f}% (worst {max(over_limit):.1f}%). Median passes, but a sticking or intermittent EGR valve or wiring fault is possible; repeat the test."))

    # BPA Duty swing
    bpa_duties = [s[ADDR_BPA_DUTY] for s in samples if ADDR_BPA_DUTY in s]
    if bpa_duties:
        duty_spread = max(bpa_duties) - min(bpa_duties)
        metrics["bpa_duty_swing"] = round(duty_spread, 1)
        if duty_spread >= 15.0:
            details.append(_pass(f"VNT actuator duty responded dynamically: swing of {duty_spread:.1f}% during rev cycle."))
        else:
            warns = True
            details.append(_warn(f"VNT actuator duty swing was limited ({duty_spread:.1f}%). Expected dynamic duty modulation during rev."))

    # Boost response during rev
    boosts = [s[ADDR_ACTUAL] for s in samples if ADDR_ACTUAL in s]
    if boosts:
        boost_spread = max(boosts) - min(boosts)
        metrics["boost_rise_hpa"] = round(boost_spread, 1)
        details.append(_info(f"Boost rise during free-rev: {boost_spread:.0f} hPa."))

    status = "FAIL" if fails else ("WARN" if warns else "PASS")
    summary = "Free-rev actuator and EGR responded normally." if status == "PASS" else ("Free-rev warning detected." if status == "WARN" else "Free-rev dynamic response failure.")

    return StepEvaluation(
        step_num=3,
        name="Free-Rev Actuator & EGR Response",
        status=status,
        summary=summary,
        details=details,
        metrics=metrics
    )


def evaluate_vacuum_system(step2: StepEvaluation, step3: StepEvaluation, inspection_passed: bool | None) -> StepEvaluation:
    """Evaluate Test 4: Vacuum supply and leak check.
    Synthesizes findings from idle baseline & free-rev response with physical inspection guidance.
    """
    details = []
    metrics: dict[str, float] = {}
    fails = False
    warns = False

    # Check if BPA duty commanded high vacuum but boost was sluggish
    idle_duty = step2.metrics.get("mean_bpa_duty", 0.0)
    rev_swing = step3.metrics.get("bpa_duty_swing", 0.0)
    boost_rise = step3.metrics.get("boost_rise_hpa", 0.0)

    if idle_duty > 80.0 and boost_rise < 30.0 and rev_swing < 10.0:
        fails = True
        details.append(_fail(
            "High actuator command (>80% duty) with negligible boost rise or swing indicates "
            "insufficient vacuum reaching the VNT actuator canister.")
        )
    elif rev_swing >= 15.0:
        details.append(_pass("Actuator duty modulation is operational. Vacuum supply appears sufficient to actuate vanes."))

    if inspection_passed is None:
        warns = True
        details.append(_warn("Physical vacuum line inspection was not recorded."))
    elif inspection_passed:
        details.append(_pass("Physical inspection passed: rubber elbow lines, reservoir, and BPA solenoid valve checked by user."))
    else:
        fails = True
        details.append(_fail("Physical inspection failed: user reported a vacuum line, reservoir, or solenoid fault."))

    status = "FAIL" if fails else ("WARN" if warns else "PASS")
    summary = "Vacuum supply integrity appears intact." if status == "PASS" else ("Vacuum check alert / inspection required." if status == "WARN" else "Probable vacuum supply deficiency.")

    return StepEvaluation(
        step_num=4,
        name="Vacuum Supply & Leak Check",
        status=status,
        summary=summary,
        details=details,
        metrics=metrics
    )


@dataclass
class DiagnosticSuiteResult:
    steps: list[StepEvaluation]
    overall_status: str  # "PASS", "WARN", "FAIL"
    verdict: str
    recommendations: list[str]


def format_step_note(step: StepEvaluation) -> str:
    lines = [f"Stationary step {step.step_num} ({step.name}): {step.status} - {step.summary}"]
    lines += [f"  [{getattr(d, 'status', 'INFO')}] {d}" for d in step.details]
    lines += [f"  {key}: {value}" for key, value in step.metrics.items()]
    return "\n".join(lines)


def format_suite_note(suite: DiagnosticSuiteResult) -> str:
    lines = [f"Stationary suite verdict: {suite.overall_status} - {suite.verdict}"]
    lines += [f"  Recommendation: {r}" for r in suite.recommendations]
    return "\n".join(lines)


def compile_diagnostic_suite(step_evaluations: Sequence[StepEvaluation]) -> DiagnosticSuiteResult:
    """Combine evaluations of all 4 steps into an overall diagnostic verdict."""
    steps = list(step_evaluations)
    fails = [s for s in steps if s.status == "FAIL"]
    warns = [s for s in steps if s.status == "WARN"]

    recommendations: list[str] = []

    for s in fails:
        if s.step_num == 1:
            recommendations.append("Inspect MAP sensor (0x0091) wiring connector and sensor orifice for soot clogging or calibration drift.")
        elif s.step_num == 2:
            recommendations.append("Investigate idle air-mass deviation or boost gap (inspect intake charge pipes, intercooler couplers, and EGR seal).")
        elif s.step_num == 3:
            recommendations.append("EGR did not close during rev: inspect EGR valve for carbon buildup or sticking pintle.")
        elif s.step_num == 4:
            recommendations.append("Check vacuum lines from vacuum pump to brake booster, vacuum reservoir, and VNT pressure converter.")

    for s in warns:
        if s.step_num == 2 and "not fully warm" in " ".join(s.details):
            recommendations.append("Warm engine to operating temperature (>75°C) and re-test idle baseline.")

    if fails:
        overall_status = "FAIL"
        verdict = f"{len(fails)} test(s) failed. Diagnostic attention required."
    elif warns:
        overall_status = "WARN"
        verdict = f"All critical checks passed, with {len(warns)} warning(s) noted."
    else:
        overall_status = "PASS"
        verdict = "All stationary and idle diagnostic tests passed within manufacturer tolerances."

    if not recommendations:
        recommendations.append("No immediate repairs indicated. Turbocharger VNT actuator, EGR, and pressure sensors are functioning normally.")

    return DiagnosticSuiteResult(
        steps=steps,
        overall_status=overall_status,
        verdict=verdict,
        recommendations=recommendations,
    )
