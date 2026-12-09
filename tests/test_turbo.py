from obd_reader.playback import load_recording
from obd_reader.turbo import (
    ADDR_ACTUAL,
    ADDR_AIR_MASS_DEV,
    ADDR_CHARGE_TEMP,
    ADDR_EGR_POS,
    ADDR_INTAKE_TEMP,
    ADDR_TARGET,
    GAP_KEY,
    BinStat,
    DevBinStat,
    TempBinStat,
    TurboDiagnostic,
    actuator_lag,
    actuator_lag_status,
    air_mass_dev_bins,
    air_mass_dev_status,
    diagnose,
    gap_by_rpm,
    gap_by_torque,
    gap_status,
    intercooler_bins,
    intercooler_status,
    load_turbo_samples,
    replay_series,
)

HEADER = (
    "Time,Elapsed [s],Boost target (0x00C6),Boost actual (0x0091),Governor duty (0x189E),"
    "Engine speed (0x009E),Engine torque (0x0004),Vehicle speed (0x000D),"
    "Charge air temp (0x00AE),Intake air temp (0x000F),Air-mass dev (0x13E2),"
    "EGR position (0x0099)\n"
)


def write_log(tmp_path, rows):
    path = tmp_path / "obd_session_test.csv"
    path.write_text(HEADER + "".join(rows), encoding="utf-8")
    return path


def steady_rows(count, rpm=2000, speed=50, torque=30, target=1800, actual=1700, start=0,
                charge_temp=45, intake_temp=25, air_mass_dev=50, egr_pos=30):
    return [
        f"t,{float(start + i):.1f},{target},{actual},40,{rpm},{torque},{speed},"
        f"{charge_temp},{intake_temp},{air_mass_dev},{egr_pos}\n"
        for i in range(count)
    ]


def test_replay_series_gap_pairs_boost_by_time(tmp_path):
    recording = load_recording(write_log(tmp_path, steady_rows(3, target=1800, actual=1650)))
    series = replay_series(recording, [ADDR_TARGET, ADDR_ACTUAL])
    assert series[GAP_KEY].times == [0.0, 1.0, 2.0]
    assert series[GAP_KEY].values == [150, 150, 150]


def test_gap_is_target_minus_actual(tmp_path):
    samples = load_turbo_samples(write_log(tmp_path, steady_rows(3, target=1800, actual=1650)))
    assert [s.gap for s in samples] == [150, 150, 150]


def test_flat_section_is_steady_and_ramp_is_not(tmp_path):
    rows = steady_rows(30) + [
        f"t,{float(i):.1f},1800,1700,40,{2000 + (i - 30) * 300},30,50,45,25,50,30\n"
        for i in range(30, 60)
    ]
    samples = load_turbo_samples(write_log(tmp_path, rows))
    assert samples[15].steady
    assert not samples[45].steady


def test_edges_without_full_window_are_not_steady(tmp_path):
    samples = load_turbo_samples(write_log(tmp_path, steady_rows(30)))
    assert not samples[0].steady
    assert not samples[-1].steady
    assert samples[15].steady


def test_rows_missing_boost_are_skipped(tmp_path):
    rows = steady_rows(2) + ["t,2.0,,1700,40,2000,30,50,45,25,50,30\n"]
    samples = load_turbo_samples(write_log(tmp_path, rows))
    assert [s.time for s in samples] == [0.0, 1.0]


def test_gap_by_rpm_bins_steady_samples_only(tmp_path):
    rows = steady_rows(30, rpm=2000, target=1800, actual=1700) + steady_rows(
        30, rpm=2600, target=1900, actual=1500, start=30
    )
    samples = load_turbo_samples(write_log(tmp_path, rows))
    bins = gap_by_rpm(samples)
    assert [(b.low, b.count, b.mean_gap) for b in bins] == [
        (2000.0, 20, 100.0),
        (2500.0, 20, 400.0),
    ]


def test_gap_by_rpm_transient_selects_non_steady_samples(tmp_path):
    rows = steady_rows(30, rpm=2000, target=1800, actual=1700) + [
        f"t,{float(30 + i):.1f},1800,1000,40,{2600 + i * 10},30,50,45,25,50,30\n"
        for i in range(5)
    ]
    samples = load_turbo_samples(write_log(tmp_path, rows))
    transient = {b.low: (b.count, b.mean_gap) for b in gap_by_rpm(samples, steady=False)}
    assert transient[2500.0] == (5, 800.0)
    assert 2000.0 in transient


def test_gap_status_thresholds():
    def stat(count, mean_gap):
        return BinStat(low=0.0, high=250.0, count=count, mean_gap=mean_gap)

    assert gap_status(stat(10, 50.0)) == "Good"
    assert gap_status(stat(10, -50.0)) == "Good"
    assert gap_status(stat(10, 120.0)) == "Borderline"
    assert gap_status(stat(10, -150.0)) == "Borderline"
    assert gap_status(stat(10, 150.1)) == "Investigate"
    assert gap_status(stat(9, 500.0)) == "Few samples"


def test_gap_by_torque_skips_transient_samples(tmp_path):
    rows = steady_rows(30, torque=30, target=1800, actual=1700) + [
        "t,30.0,1800,1000,40,3000,30,50,45,25,50,30\n"
    ]
    samples = load_turbo_samples(write_log(tmp_path, rows))
    assert not samples[-1].steady
    bins = gap_by_torque(samples)
    assert len(bins) == 1
    assert bins[0].low == 30.0
    assert bins[0].count == 20


# --- New field tests ---

def test_turbo_sample_has_new_fields(tmp_path):
    samples = load_turbo_samples(write_log(tmp_path, steady_rows(3)))
    s = samples[0]
    assert s.charge_temp == 45.0
    assert s.intake_temp == 25.0
    assert s.air_mass_dev == 50.0
    assert s.egr_pos == 30.0


def test_turbo_sample_new_fields_none_when_missing(tmp_path):
    rows = [
        "t,0.0,1800,1700,40,2000,30,50,,,,\n",
        "t,1.0,1800,1700,40,2000,30,50,,,,\n",
    ] * 20
    samples = load_turbo_samples(write_log(tmp_path, rows))
    s = samples[10]
    assert s.charge_temp is None
    assert s.intake_temp is None
    assert s.air_mass_dev is None
    assert s.egr_pos is None


# --- Intercooler tests ---

def test_intercooler_bins_computes_temp_drop(tmp_path):
    rows = steady_rows(30, charge_temp=40, intake_temp=70)
    samples = load_turbo_samples(write_log(tmp_path, rows))
    bins = intercooler_bins(samples)
    assert len(bins) == 1
    assert bins[0].mean_drop == 30.0
    assert bins[0].mean_intake_temp == 70.0
    assert bins[0].mean_charge_temp == 40.0


def test_intercooler_status_thresholds():
    def stat(count, drop):
        return TempBinStat(low=0, high=250, count=count, mean_charge_temp=40,
                           mean_intake_temp=70, mean_drop=drop)

    assert intercooler_status(stat(10, 35.0)) == "Good"
    assert intercooler_status(stat(10, 20.0)) == "Borderline"
    assert intercooler_status(stat(10, 10.0)) == "Investigate"
    assert intercooler_status(stat(5, 35.0)) == "Few samples"


# --- Air-mass deviation tests ---

def test_air_mass_dev_bins(tmp_path):
    rows = steady_rows(30, air_mass_dev=80)
    samples = load_turbo_samples(write_log(tmp_path, rows))
    bins = air_mass_dev_bins(samples)
    assert len(bins) == 1
    assert bins[0].mean_dev == 80.0
    assert bins[0].mean_abs_dev == 80.0


def test_air_mass_dev_status_thresholds():
    def stat(count, abs_dev):
        return DevBinStat(low=0, high=250, count=count, mean_dev=abs_dev, mean_abs_dev=abs_dev)

    assert air_mass_dev_status(stat(10, 50.0)) == "Good"
    assert air_mass_dev_status(stat(10, 200.0)) == "Borderline"
    assert air_mass_dev_status(stat(10, 400.0)) == "Investigate"
    assert air_mass_dev_status(stat(5, 50.0)) == "Few samples"


# --- Actuator lag tests ---

def test_actuator_lag_insufficient_data(tmp_path):
    samples = load_turbo_samples(write_log(tmp_path, steady_rows(5)))
    assert actuator_lag(samples) is None


def test_actuator_lag_status():
    assert actuator_lag_status(None) == "Insufficient data"
    assert actuator_lag_status(0.3) == "Good"
    assert actuator_lag_status(1.0) == "Borderline"
    assert actuator_lag_status(2.0) == "Investigate"


# --- Diagnostic summary tests ---

def test_diagnose_empty():
    diag = diagnose([])
    assert "No turbo data" in diag.overall


def test_diagnose_healthy(tmp_path):
    rows = steady_rows(30, target=1800, actual=1790, charge_temp=40, intake_temp=70,
                       air_mass_dev=50, egr_pos=30)
    samples = load_turbo_samples(write_log(tmp_path, rows))
    diag = diagnose(samples)
    assert "healthy" in diag.overall.lower() or "no significant issues" in diag.overall.lower()
    assert "good" in diag.boost.lower()
    assert "good" in diag.intercooler.lower()
    assert "good" in diag.air_mass.lower()
    assert "normally" in diag.egr


def test_diagnose_underboost(tmp_path):
    rows = steady_rows(30, target=2500, actual=2000, charge_temp=40, intake_temp=70,
                       air_mass_dev=50, egr_pos=30)
    samples = load_turbo_samples(write_log(tmp_path, rows))
    diag = diagnose(samples)
    assert len(diag.items) >= 1
    assert any("Boost" in item for item in diag.items)


def test_diagnose_stuck_egr(tmp_path):
    rows = steady_rows(30, egr_pos=80)
    samples = load_turbo_samples(write_log(tmp_path, rows))
    diag = diagnose(samples)
    assert any("EGR" in item for item in diag.items)


def test_diagnose_missing_temp_data(tmp_path):
    rows = [
        "t,0.0,1800,1700,40,2000,30,50,,,,\n",
        "t,1.0,1800,1700,40,2000,30,50,,,,\n",
    ] * 20
    samples = load_turbo_samples(write_log(tmp_path, rows))
    diag = diagnose(samples)
    assert "No charge-air temperature data" in diag.intercooler
    assert "No air-mass deviation data" in diag.air_mass
    assert "No EGR position data" in diag.egr

def test_evaluate_stationary_koeo():
    from obd_reader.turbo import TurboSample, evaluate_stationary, evaluate_stationary_text

    # Normal KOEO: speed=0, rpm=0, actual=1010, atmos=1013
    samples = [
        TurboSample(time=float(i), target=1000, actual=1010, gap=10, duty=50,
                    rpm=0, torque=0, speed=0, steady=True, atmos=1013)
        for i in range(10)
    ]
    findings, issues = evaluate_stationary(samples)
    assert len(issues) == 0
    assert any("KOEO plausibility normal" in f for f in findings)
    assert "KOEO plausibility normal" in evaluate_stationary_text(samples)

    # Offset KOEO: actual=1080, atmos=1000 (diff=80 > 30)
    bad_koeo = [
        TurboSample(time=float(i), target=1000, actual=1080, gap=80, duty=50,
                    rpm=0, torque=0, speed=0, steady=True, atmos=1000)
        for i in range(10)
    ]
    findings, issues = evaluate_stationary(bad_koeo)
    assert len(issues) == 1
    assert "KOEO MAP sensor plausibility failure" in issues[0]


def test_evaluate_stationary_idle_and_freerev():
    from obd_reader.turbo import TurboSample, evaluate_stationary

    # Idle samples (speed=0, rpm=800) with good boost & egr
    idle_samples = [
        TurboSample(time=float(i), target=1000, actual=1005, gap=5, duty=70,
                    rpm=800, torque=15, speed=0, steady=True, atmos=1005, egr_pos=35)
        for i in range(15)
    ]
    findings, issues = evaluate_stationary(idle_samples)
    assert len(issues) == 0
    assert any("Idle baseline" in f for f in findings)

    # Free rev test with open EGR (>15%)
    rev_samples = idle_samples + [
        TurboSample(time=float(20 + i), target=1300, actual=1200, gap=100, duty=40,
                    rpm=2500, torque=30, speed=0, steady=False, atmos=1005, egr_pos=25)
        for i in range(5)
    ]
    findings, issues = evaluate_stationary(rev_samples)
    assert len(issues) == 1
    assert "Free-rev EGR did not close sufficiently" in issues[0]

