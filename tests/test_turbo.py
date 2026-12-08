from obd_reader.playback import load_recording
from obd_reader.turbo import (
    ADDR_ACTUAL,
    ADDR_TARGET,
    GAP_KEY,
    BinStat,
    gap_by_rpm,
    gap_by_torque,
    gap_status,
    load_turbo_samples,
    replay_series,
)

HEADER = (
    "Time,Elapsed [s],Boost target (0x00C6),Boost actual (0x0091),Governor duty (0x189E),"
    "Engine speed (0x009E),Engine torque (0x0004),Vehicle speed (0x000D)\n"
)


def write_log(tmp_path, rows):
    path = tmp_path / "obd_session_test.csv"
    path.write_text(HEADER + "".join(rows), encoding="utf-8")
    return path


def steady_rows(count, rpm=2000, speed=50, torque=30, target=1800, actual=1700, start=0):
    return [
        f"t,{float(start + i):.1f},{target},{actual},40,{rpm},{torque},{speed}\n"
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
        f"t,{float(i):.1f},1800,1700,40,{2000 + (i - 30) * 300},30,50\n" for i in range(30, 60)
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
    rows = steady_rows(2) + ["t,2.0,,1700,40,2000,30,50\n"]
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
        f"t,{float(30 + i):.1f},1800,1000,40,{2600 + i * 10},30,50\n" for i in range(5)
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
        "t,30.0,1800,1000,40,3000,30,50\n"
    ]
    samples = load_turbo_samples(write_log(tmp_path, rows))
    assert not samples[-1].steady
    bins = gap_by_torque(samples)
    assert len(bins) == 1
    assert bins[0].low == 30.0
    assert bins[0].count == 20
