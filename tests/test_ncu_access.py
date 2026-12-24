"""Synthetic profiler outputs exercise verdicts; no GPU or real NCU is used."""

import contextlib
import csv
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "probe_ncu_access.py"
SPEC = importlib.util.spec_from_file_location("probe_ncu_access", SCRIPT)
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


def counter_csv(metrics=probe.METRICS, *, launch="0", process="123", device="0"):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Process ID", "Device", "Kernel Name", "Metric Name", "Metric Value"])
    for metric in metrics:
        writer.writerow([launch, process, device, "synthetic_kernel", metric, "1,234.5"])
    return output.getvalue()


class NcuAccessTests(unittest.TestCase):
    def invoke(self, stdout, *, stderr="", exit_code=0):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "probe.json"
            with patch.object(
                probe.subprocess, "run",
                return_value=subprocess.CompletedProcess([], exit_code, stdout, stderr),
            ) as run, contextlib.redirect_stdout(io.StringIO()):
                probe.main(["--ncu", "synthetic-ncu", "--output", str(output), "reviewed-target"])
            result = json.loads(output.read_text())
            self.assertIn("--csv", run.call_args.args[0])
            self.assertEqual(run.call_args.args[0][-1], "reviewed-target")
            self.assertEqual(result["stdout"], stdout)
            self.assertEqual(result["stderr"], stderr)
            return result

    def test_zero_exit_without_observations_is_inconclusive(self):
        for text in ("", "==WARNING== No kernels were profiled.\n", "profile_runner_ok\n", counter_csv(())):
            with self.subTest(text=text):
                result = self.invoke(text)
                self.assertEqual(result["status"], "INCONCLUSIVE")
                self.assertEqual(result["observed_kernels_with_required_metrics"], 0)

    def test_complete_csv_is_available_for_this_execution_only(self):
        result = self.invoke("==PROF== Connected\n" + counter_csv())
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["observed_kernels_with_required_metrics"], 1)
        self.assertEqual(result["required_metrics"], list(probe.METRICS))
        self.assertEqual(result["schema_version"], "ncu-counter-access-probe-v2")

    def test_permission_error_overrides_exit_code_and_partial_output(self):
        for stdout, stderr in (
            ("==ERROR== ERR_NVGPUCTRPERM", ""),
            (counter_csv(), "==ERROR== ERR_NVGPUCTRPERM"),
        ):
            self.assertEqual(self.invoke(stdout, stderr=stderr)["status"], "DENIED")
        self.assertEqual(self.invoke(counter_csv(), exit_code=1)["status"], "INCONCLUSIVE")
        self.assertEqual(self.invoke(counter_csv(), stderr="==ERROR== lost context")["status"], "INCONCLUSIVE")

    def test_partial_metrics_cannot_join_across_execution_identities(self):
        first = counter_csv(probe.METRICS[:1])
        for identity in ({"launch": "1"}, {"process": "456"}, {"device": "1"}):
            with self.subTest(identity=identity):
                second = counter_csv(probe.METRICS[1:], **identity)
                self.assertEqual(self.invoke(first + second)["status"], "INCONCLUSIVE")

    def test_invalid_or_duplicate_values_are_not_observations(self):
        for invalid in ("nan", "inf", "-1", "N/A"):
            self.assertEqual(self.invoke(counter_csv().replace("1,234.5", invalid))["status"], "INCONCLUSIVE")
            self.assertEqual(self.invoke(counter_csv().replace("1,234.5", invalid) + counter_csv())["status"], "INCONCLUSIVE")
        self.assertEqual(self.invoke(counter_csv() + counter_csv())["status"], "INCONCLUSIVE")
        self.assertEqual(self.invoke(counter_csv().replace('"1,234.5"', '"unterminated'))["status"], "INCONCLUSIVE")


if __name__ == "__main__":
    unittest.main()
