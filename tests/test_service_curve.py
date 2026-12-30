"""Fit uncertainty must describe the same median estimator as the point fit."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ServiceCurveTests(unittest.TestCase):
    def run_fit(self, rows, bootstrap=2000):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        source, output = directory / "samples.csv", directory / "fit.json"
        source.write_text("repeat,gpu_us\n" + "".join(f"{x},{y}\n" for x, y in rows))
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/fit_service_curve.py"),
             "--input", str(source), "--output", str(output),
             "--bootstrap", str(bootstrap)],
            capture_output=True, text=True, check=False,
        )
        return result, json.loads(output.read_text()) if output.exists() else None

    def test_interval_resamples_the_median_not_a_single_timing(self):
        # One outlier in nine measurements affects a single-draw slope often,
        # but rarely changes the median of nine resampled measurements. A
        # distribution of individual timing differences gives [-80,120] here.
        rows = [(0, 10)] * 8 + [(0, 110)] + [(1, 30)] * 8 + [(1, 130)]
        result, report = self.run_fit(rows)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["fit"]["beta"], 20)
        self.assertEqual(report["fit"]["beta_p025"], 20)
        self.assertEqual(report["fit"]["beta_p975"], 20)

    def test_noiseless_fit_and_uncertainty_description(self):
        result, report = self.run_fit([(x, 1 + 2*x) for x in (0, 1, 2) for _ in range(3)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["schema_version"], "service-curve-fit-v2")
        self.assertEqual(report["fit"]["alpha"], 1)
        self.assertEqual(report["fit"]["beta"], 2)
        self.assertEqual(report["fit"]["beta_p025"], 2)
        self.assertEqual(report["fit"]["beta_p975"], 2)
        self.assertEqual(report["bootstrap"]["statistic"], "OLS of per-x medians")
        self.assertEqual(report["bootstrap"]["resamples"], 2000)
        self.assertEqual(report["bootstrap"]["singleton_x_values"], [])

    def test_singleton_groups_expose_missing_repeat_information(self):
        result, report = self.run_fit([(0, 1), (1, 3)], bootstrap=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["bootstrap"]["singleton_x_values"], [0, 1])
        self.assertIn("Singleton", " ".join(report["bootstrap"]["limitations"]))

    def test_zero_bootstrap_count_is_rejected_before_output(self):
        result, report = self.run_fit([(0, 1), (1, 3)], bootstrap=0)
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(report)
        self.assertIn("--bootstrap must be positive", result.stderr)

    def test_nonfinite_measurements_are_not_fitted(self):
        for axis in ("x", "y"):
            for value in ("nan", "inf", "-inf"):
                with self.subTest(axis=axis, value=value):
                    last_row = (value, 3) if axis == "x" else (1, value)
                    result, report = self.run_fit([(0, 1), last_row])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIsNone(report)
                    self.assertIn("must be finite", result.stderr)


if __name__ == "__main__":
    unittest.main()
