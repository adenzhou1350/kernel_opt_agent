"""Malformed or missing timing observations must not silently become wins."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import deterministic_output_parity as parity  # noqa: E402


GOOD_ROWS = "1,a,10\n1,b,9\n2,a,10\n2,b,9\n3,a,10\n3,b,9\n"


class PairedSamplesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        (self.directory / "contract.txt").write_bytes(b"fixture output identity")
        self.document = {
            "schema_version": "deterministic-output-observations-v1",
            "contract": {"path": "contract.txt", "sha256": parity.digest(self.directory / "contract.txt")},
            "baseline_arm": "a", "candidate_arm": "b", "case_ids": ["case"],
            "repeat_count": 1,
            "observations": [
                {"arm": arm, "repeat_index": 0, "case_id": "case",
                 "output_sha256": hashlib.sha256(b"same output").hexdigest()}
                for arm in ("a", "b")
            ],
        }
        self.write_parity()

    def write_parity(self):
        source = self.directory / "observations.json"
        source.write_text(json.dumps(self.document))
        proof = parity.analyze(self.document, {"path": source.name, "sha256": parity.digest(source)}, source)
        self.proof = self.directory / "parity.json"
        self.proof.write_text(json.dumps(proof))

    def compare(self, rows, header="pair,candidate,duration_us\n"):
        source, output = self.directory / "samples.csv", self.directory / "comparison.json"
        source.write_bytes((header + rows).encode())
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/compare_paired.py"),
             "--input", str(source), "--output", str(output),
             "--baseline", "a", "--candidate", "b",
             "--parity-result", str(self.proof), "--bootstrap", "200"],
            capture_output=True, text=True, check=False,
        )
        return result, json.loads(output.read_text()) if output.exists() else None

    def test_valid_complete_pairs_keep_the_decision_and_input_identity(self):
        result, report = self.compare(GOOD_ROWS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["decision"], "ACCEPT")
        self.assertEqual(report["median_delta_us"], -1)
        self.assertEqual(report["complete_pair_ids"], ["1", "2", "3"])
        self.assertEqual(report["incomplete_pairs"], [])
        self.assertEqual(report["input"]["sha256"], parity.digest(self.directory / "samples.csv"))

    def test_duplicate_selected_arm_cannot_overwrite_a_slow_sample(self):
        for prior_value in (1000, 9):
            with self.subTest(prior_value=prior_value):
                rows = f"1,a,10\n1,b,{prior_value}\n1,b,9\n" + GOOD_ROWS.split("1,b,9\n", 1)[1]
                result, report = self.compare(rows)
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(report)
                self.assertIn("duplicate", result.stderr)

    def test_missing_selected_arm_keeps_pair_but_blocks_conclusive_decision(self):
        for observed, missing in (("a", "b"), ("b", "a")):
            with self.subTest(observed=observed):
                result, report = self.compare(GOOD_ROWS + f"4,{observed},10\n")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(report["complete_pairs"], 3)
                self.assertEqual(report["raw_paired_deltas_us"], [-1, -1, -1])
                self.assertEqual(report["decision"], "INCONCLUSIVE")
                self.assertEqual(report["incomplete_pairs"], [{"pair": "4", "missing_arms": [missing]}])

    def test_unselected_arm_does_not_create_a_missing_pair(self):
        result, report = self.compare(GOOD_ROWS + "4,c,17\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["decision"], "ACCEPT")
        self.assertEqual(report["ignored_rows"], 1)
        self.assertEqual(report["incomplete_pairs"], [])

    def test_invalid_selected_timings_are_rejected(self):
        for value in ("0", "-1", "nan", "inf"):
            with self.subTest(value=value):
                result, report = self.compare(GOOD_ROWS.replace("1,b,9", f"1,b,{value}"))
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(report)
                self.assertIn("positive finite", result.stderr)

    def test_duplicate_required_header_is_not_resolved_by_last_column(self):
        rows = "1,a,10,10\n1,b,1000,9\n2,a,10,10\n2,b,1000,9\n3,a,10,10\n3,b,1000,9\n"
        result, report = self.compare(rows, "pair,candidate,duration_us,duration_us\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(report)
        self.assertIn("columns", result.stderr)

    def test_failed_output_parity_is_still_rejected(self):
        self.document["observations"][1]["output_sha256"] = hashlib.sha256(b"different").hexdigest()
        self.write_parity()
        result, report = self.compare(GOOD_ROWS)
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(report)
        self.assertIn("parity failed", result.stderr)


if __name__ == "__main__":
    unittest.main()
