"""Tests for stationary test routines and guided diagnostics."""

import unittest
from obd_reader.stationary_test import (
    ADDR_ACTUAL,
    ADDR_AIR_MASS_DEV,
    ADDR_ATMOS,
    ADDR_BPA_DUTY,
    ADDR_CHARGE_TEMP,
    ADDR_COOLANT_TEMP,
    ADDR_DUTY,
    ADDR_EGR_POS,
    ADDR_INTAKE_TEMP,
    ADDR_RPM,
    ADDR_SPEED,
    ADDR_TARGET,
    StepEvaluation,
    compile_diagnostic_suite,
    evaluate_free_rev_samples,
    evaluate_koeo_samples,
    evaluate_vacuum_system,
    evaluate_warm_idle_samples,
    missing_sensor_evaluation,
)


class TestStationaryDiagnostics(unittest.TestCase):
    def test_koeo_pass(self):
        samples = [
            {
                ADDR_SPEED: 0.0,
                ADDR_RPM: 0.0,
                ADDR_ACTUAL: 1012.0,
                ADDR_ATMOS: 1010.0,
                ADDR_INTAKE_TEMP: 20.0,
                ADDR_CHARGE_TEMP: 21.0,
            }
            for _ in range(15)
        ]
        res = evaluate_koeo_samples(samples)
        self.assertEqual(res.status, "PASS")
        self.assertIn("KOEO", res.name)
        self.assertEqual(res.metrics["pressure_diff_hpa"], 2.0)
        self.assertEqual(res.metrics["temp_diff_c"], 1.0)

    def test_koeo_map_offset_failure(self):
        samples = [
            {
                ADDR_SPEED: 0.0,
                ADDR_RPM: 0.0,
                ADDR_ACTUAL: 1065.0,  # +55 hPa offset
                ADDR_ATMOS: 1010.0,
                ADDR_INTAKE_TEMP: 20.0,
                ADDR_CHARGE_TEMP: 20.0,
            }
            for _ in range(15)
        ]
        res = evaluate_koeo_samples(samples)
        self.assertEqual(res.status, "FAIL")
        self.assertIn("Offset MAP sensor", res.details[0])

    def test_koeo_engine_running_guard(self):
        samples = [
            {
                ADDR_SPEED: 0.0,
                ADDR_RPM: 850.0,
                ADDR_ACTUAL: 1010.0,
                ADDR_ATMOS: 1010.0,
            }
            for _ in range(5)
        ]
        res = evaluate_koeo_samples(samples)
        self.assertEqual(res.status, "FAIL")
        self.assertIn("Engine was running", res.summary)

    def test_koeo_empty(self):
        res = evaluate_koeo_samples([])
        self.assertEqual(res.status, "FAIL")
        self.assertIn("No samples", res.summary)

    def test_warm_idle_pass(self):
        samples = [
            {
                ADDR_SPEED: 0.0,
                ADDR_RPM: 800.0,
                ADDR_COOLANT_TEMP: 85.0,
                ADDR_TARGET: 1010.0,
                ADDR_ACTUAL: 1012.0,
                ADDR_BPA_DUTY: 65.0,
                ADDR_EGR_POS: 30.0,
                ADDR_AIR_MASS_DEV: 5.0,
            }
            for _ in range(25)
        ]
        res = evaluate_warm_idle_samples(samples)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.metrics["coolant_temp_c"], 85.0)
        self.assertEqual(res.metrics["mean_rpm"], 800.0)
        self.assertLess(abs(res.metrics["mean_gap_hpa"]), 5.0)

    def test_warm_idle_cold_engine_warn(self):
        samples = [
            {
                ADDR_SPEED: 0.0,
                ADDR_RPM: 820.0,
                ADDR_COOLANT_TEMP: 50.0,  # cold
                ADDR_TARGET: 1010.0,
                ADDR_ACTUAL: 1012.0,
                ADDR_BPA_DUTY: 65.0,
                ADDR_EGR_POS: 30.0,
                ADDR_AIR_MASS_DEV: 5.0,
            }
            for _ in range(20)
        ]
        res = evaluate_warm_idle_samples(samples)
        self.assertEqual(res.status, "WARN")
        self.assertTrue(any("Engine not fully warm" in d for d in res.details))

    def test_warm_idle_air_mass_deviation_failure(self):
        samples = [
            {
                ADDR_SPEED: 0.0,
                ADDR_RPM: 800.0,
                ADDR_COOLANT_TEMP: 85.0,
                ADDR_TARGET: 1010.0,
                ADDR_ACTUAL: 1012.0,
                ADDR_BPA_DUTY: 65.0,
                ADDR_EGR_POS: 30.0,
                ADDR_AIR_MASS_DEV: 150.0,  # > 100 mg/Hub
            }
            for _ in range(20)
        ]
        res = evaluate_warm_idle_samples(samples)
        self.assertEqual(res.status, "FAIL")
        self.assertTrue(any("Air-mass controller deviation high" in d for d in res.details))

    def test_free_rev_pass(self):
        samples = [
            {ADDR_RPM: 800.0, ADDR_EGR_POS: 35.0, ADDR_BPA_DUTY: 65.0, ADDR_ACTUAL: 1010.0},
            {ADDR_RPM: 1800.0, ADDR_EGR_POS: 15.0, ADDR_BPA_DUTY: 75.0, ADDR_ACTUAL: 1040.0},
            {ADDR_RPM: 2600.0, ADDR_EGR_POS: 4.0, ADDR_BPA_DUTY: 82.0, ADDR_ACTUAL: 1150.0},
            {ADDR_RPM: 2800.0, ADDR_EGR_POS: 2.0, ADDR_BPA_DUTY: 55.0, ADDR_ACTUAL: 1120.0},
            {ADDR_RPM: 1400.0, ADDR_EGR_POS: 10.0, ADDR_BPA_DUTY: 62.0, ADDR_ACTUAL: 1030.0},
            {ADDR_RPM: 800.0, ADDR_EGR_POS: 30.0, ADDR_BPA_DUTY: 65.0, ADDR_ACTUAL: 1010.0},
        ]
        res = evaluate_free_rev_samples(samples)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.metrics["peak_rpm"], 2800.0)
        self.assertEqual(res.metrics["min_egr_rev"], 2.0)
        self.assertEqual(res.metrics["bpa_duty_swing"], 27.0)

    def test_free_rev_egr_not_closing(self):
        samples = [
            {ADDR_RPM: 800.0, ADDR_EGR_POS: 35.0, ADDR_BPA_DUTY: 65.0, ADDR_ACTUAL: 1010.0},
            {ADDR_RPM: 2500.0, ADDR_EGR_POS: 25.0, ADDR_BPA_DUTY: 80.0, ADDR_ACTUAL: 1100.0},
            {ADDR_RPM: 2700.0, ADDR_EGR_POS: 22.0, ADDR_BPA_DUTY: 60.0, ADDR_ACTUAL: 1110.0},
            {ADDR_RPM: 800.0, ADDR_EGR_POS: 35.0, ADDR_BPA_DUTY: 65.0, ADDR_ACTUAL: 1010.0},
        ]
        res = evaluate_free_rev_samples(samples)
        self.assertEqual(res.status, "FAIL")
        self.assertTrue(any("EGR failed to close" in d for d in res.details))

    def test_free_rev_intermittent_egr_fault_warns_when_median_passes(self):
        def rev(egr_min):
            return [
                {ADDR_RPM: 800.0, ADDR_EGR_POS: 35.0, ADDR_BPA_DUTY: 65.0, ADDR_ACTUAL: 1010.0},
                {ADDR_RPM: 2600.0, ADDR_EGR_POS: egr_min, ADDR_BPA_DUTY: 80.0, ADDR_ACTUAL: 1120.0},
                {ADDR_RPM: 2400.0, ADDR_EGR_POS: egr_min + 2.0, ADDR_BPA_DUTY: 60.0, ADDR_ACTUAL: 1060.0},
            ]
        samples = rev(3.8) + rev(17.2) + rev(5.7) + [{ADDR_RPM: 800.0, ADDR_EGR_POS: 35.0}]
        res = evaluate_free_rev_samples(samples)
        self.assertEqual(res.status, "WARN")
        self.assertEqual(res.metrics["revs_counted"], 3.0)
        self.assertEqual(res.metrics["median_rev_min_egr"], 5.7)
        self.assertEqual(res.metrics["revs_over_limit"], 1.0)
        self.assertTrue(any("EGR intermittent" in d for d in res.details))

    def test_free_rev_consistent_egr_fault_fails_across_revs(self):
        def rev(egr_min):
            return [
                {ADDR_RPM: 800.0, ADDR_EGR_POS: 35.0, ADDR_BPA_DUTY: 65.0, ADDR_ACTUAL: 1010.0},
                {ADDR_RPM: 2600.0, ADDR_EGR_POS: egr_min, ADDR_BPA_DUTY: 80.0, ADDR_ACTUAL: 1120.0},
                {ADDR_RPM: 2400.0, ADDR_EGR_POS: egr_min + 2.0, ADDR_BPA_DUTY: 60.0, ADDR_ACTUAL: 1060.0},
            ]
        samples = rev(17.2) + rev(16.0) + rev(18.5) + [{ADDR_RPM: 800.0, ADDR_EGR_POS: 35.0}]
        res = evaluate_free_rev_samples(samples)
        self.assertEqual(res.status, "FAIL")
        self.assertTrue(any("EGR failed to close" in d for d in res.details))

    def test_vacuum_system_evaluation(self):
        step2 = StepEvaluation(2, "Idle", "PASS", "Normal", metrics={"mean_bpa_duty": 65.0})
        step3 = StepEvaluation(3, "Rev", "PASS", "Normal", metrics={"bpa_duty_swing": 25.0, "boost_rise_hpa": 120.0})
        res = evaluate_vacuum_system(step2, step3, inspection_passed=True)
        self.assertEqual(res.status, "PASS")
        self.assertIn("Vacuum supply integrity appears intact", res.summary)

    def test_vacuum_inspection_not_recorded_warns(self):
        step2 = StepEvaluation(2, "Idle", "PASS", "Normal", metrics={"mean_bpa_duty": 65.0})
        step3 = StepEvaluation(3, "Rev", "PASS", "Normal", metrics={"bpa_duty_swing": 25.0, "boost_rise_hpa": 120.0})
        res = evaluate_vacuum_system(step2, step3, inspection_passed=None)
        self.assertEqual(res.status, "WARN")

    def test_vacuum_inspection_failed_fails(self):
        step2 = StepEvaluation(2, "Idle", "PASS", "Normal", metrics={"mean_bpa_duty": 65.0})
        step3 = StepEvaluation(3, "Rev", "PASS", "Normal", metrics={"bpa_duty_swing": 25.0, "boost_rise_hpa": 120.0})
        res = evaluate_vacuum_system(step2, step3, inspection_passed=False)
        self.assertEqual(res.status, "FAIL")

    def test_compile_diagnostic_suite(self):
        step1 = StepEvaluation(1, "KOEO", "PASS", "Normal")
        step2 = StepEvaluation(2, "Idle", "PASS", "Normal")
        step3 = StepEvaluation(3, "Rev", "PASS", "Normal")
        step4 = StepEvaluation(4, "Vacuum", "PASS", "Normal")

        suite = compile_diagnostic_suite([step1, step2, step3, step4])
        self.assertEqual(suite.overall_status, "PASS")
        self.assertIn("passed within manufacturer tolerances", suite.verdict)

        # With a failure in step 1
        step1_fail = StepEvaluation(1, "KOEO", "FAIL", "MAP sensor offset")
        suite_fail = compile_diagnostic_suite([step1_fail, step2, step3, step4])
        self.assertEqual(suite_fail.overall_status, "FAIL")
        self.assertGreater(len(suite_fail.recommendations), 0)
        self.assertIn("MAP sensor", suite_fail.recommendations[0])

    def test_missing_sensor_fails_step(self):
        samples = [{ADDR_RPM: 800.0, ADDR_ACTUAL: 1012.0}, {ADDR_RPM: 805.0, ADDR_ACTUAL: 1011.0}]
        res = missing_sensor_evaluation(2, "Warm Idle", samples, (ADDR_RPM, ADDR_ACTUAL, ADDR_EGR_POS))
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(len(res.details), 1)
        self.assertIn("EGR position", res.details[0])

    def test_all_sensors_present_no_override(self):
        samples = [{ADDR_RPM: 800.0, ADDR_EGR_POS: 30.0}]
        self.assertIsNone(missing_sensor_evaluation(2, "Warm Idle", samples, (ADDR_RPM, ADDR_EGR_POS)))

    def test_no_samples_defers_to_evaluator(self):
        self.assertIsNone(missing_sensor_evaluation(2, "Warm Idle", [], (ADDR_RPM,)))


if __name__ == "__main__":
    unittest.main()
