"""Captured NVLink text must not become invented peer wiring or bandwidth."""

from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hardware_nvlink as nvlink


UUID = "GPU-00000000-1111-2222-3333-444444444444"
OTHER = "GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
DEVICES = [{"index": 2, "uuid": UUID}, {"index": 7, "uuid": OTHER}]
IDENTITY = f"7, {OTHER}\n2, {UUID}\n"
HEADER = f"GPU 2: NVIDIA B300 SXM6 AC (UUID: {UUID})\n"
STATUS = HEADER + "\t Link 0: 53.125 GB/s\n\t Link 1: Inactive\n\t Link 2: Sleep\n"
PEERS = (
    HEADER
    + "\t Link 0: FFFFFFFF:FF:FF.0\n\t Link 1: 00000000:2A:00.0\n\t Link 2: FFFFFFFF:FF:FF.0\n"
)


def done(text="", code=0):
    return subprocess.CompletedProcess([], code, text, "")


class NVLinkTests(unittest.TestCase):
    def inspect(self, responses):
        with (
            patch.object(nvlink.shutil, "which", return_value="/tools/nvidia-smi"),
            patch.object(nvlink.subprocess, "run", side_effect=responses) as run,
        ):
            result = nvlink.inspect_nvlink(DEVICES, UUID)
        allowed = {
            ("--query-gpu=index,uuid", "--format=csv,noheader,nounits"),
            ("--version",),
            ("nvlink", "--help"),
            ("nvlink", "--status", "--id", UUID),
            ("nvlink", "--pcibusid", "--id", UUID),
        }
        for call in run.call_args_list:
            self.assertIn(tuple(call.args[0][1:]), allowed)
            self.assertFalse(call.kwargs.get("shell", False))
            self.assertLessEqual(call.kwargs["timeout"], 10)
        self.assertEqual(run.call_count, len(result["evidence"]["commands"]))
        return result

    def responses(self, status=STATUS, peers=PEERS, after=IDENTITY):
        return [
            done(IDENTITY),
            done("NVSMI version fixture"),
            done("--status --pcibusid"),
            done(status),
            done(peers),
            done(after),
        ]

    def test_uuid_bound_passive_observation_preserves_units_and_unknown_peers(self):
        result = self.inspect(self.responses())
        self.assertEqual(result["status"], "OBSERVED")
        self.assertEqual(
            [r["state"] for r in result["links"]], ["ACTIVE", "INACTIVE", "SLEEP"]
        )
        self.assertEqual(
            result["links"][0]["reported_rate"], {"value": 53.125, "unit": "GB/s"}
        )
        self.assertIsNone(result["links"][0]["remote_pci_bus_id"])
        self.assertEqual(result["links"][1]["remote_pci_bus_id"], "00000000:2A:00.0")
        self.assertNotIn("aggregate_bandwidth", result)
        self.assertIn("not measured", " ".join(result["unknowns"]))

    def test_header_and_link_errors_never_attach_partial_status(self):
        for raw in (
            STATUS.replace(UUID, OTHER),
            STATUS + "Link 0: Sleep\n",
            HEADER,
            HEADER + "Link 0: Not Supported\n",
            STATUS + "unexpected\n",
            HEADER + "Link 0: 0 GB/s\n",
            STATUS.replace("GB/s", "Gb/s"),
            STATUS.replace("Link 1", "\x1b[2JLink 1"),
        ):
            with self.subTest(raw=raw):
                result = self.inspect(self.responses(status=raw)[:4] + [done(IDENTITY)])
                self.assertEqual(result["status"], "UNAVAILABLE")
                self.assertEqual(result["links"], [])

    def test_reported_unsupported_device_skips_remote_address_query(self):
        raw = HEADER + "Device does not have or support Nvlink\n"
        result = self.inspect(self.responses(status=raw)[:4] + [done(IDENTITY)])
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["links"], [])
        self.assertIn("Installed tool reports", result["unknowns"][-1])
        self.assertEqual(len(result["evidence"]["commands"]), 5)

    def test_color_only_ansi_and_b300_eighteen_link_format(self):
        raw = (
            "\x1b[1m"
            + HEADER.rstrip()
            + "\x1b[0m\n"
            + "".join(f"\t Link {i}: 53.125 GB/s\n" for i in range(18))
        )
        links = nvlink.parse_status(raw, 2, UUID)
        self.assertEqual(len(links), 18)
        self.assertTrue(all(row["state"] == "ACTIVE" for row in links))

    def test_remote_pci_failure_keeps_status_but_does_not_guess_endpoint(self):
        for raw in (
            PEERS.replace("Link 2", "Link 3"),
            PEERS.replace("2A:00.0", "??:00.0"),
        ):
            result = self.inspect(self.responses(peers=raw))
            self.assertEqual(result["status"], "OBSERVED")
            self.assertTrue(
                all(r["remote_pci_bus_id"] is None for r in result["links"])
            )

    def test_post_query_identity_change_or_failure_discards_all_links(self):
        for after in (
            done(IDENTITY.replace("7,", "8,")),
            done("", 1),
            subprocess.TimeoutExpired(["nvidia-smi"], 2),
        ):
            result = self.inspect(self.responses()[:-1] + [after])
            self.assertNotEqual(result["status"], "OBSERVED")
            self.assertEqual(result["links"], [])

    def test_help_and_preflight_fail_without_speculative_queries(self):
        for responses in (
            [done("", 1)],
            [done(IDENTITY.replace("2,", "3,"))],
            [done(IDENTITY), done(), done("unknown command", 1)],
        ):
            result = self.inspect(responses)
            self.assertEqual(result["links"], [])

    def test_timeout_preserved_without_retry_or_false_zero_links(self):
        timeout = subprocess.TimeoutExpired(
            ["nvidia-smi"], 10, output=b"partial status"
        )
        result = self.inspect(
            [done(IDENTITY), done(), done("--status"), timeout, done(IDENTITY)]
        )
        self.assertEqual(result["status"], "UNAVAILABLE")
        record = result["evidence"]["commands"][3]
        self.assertEqual(record["stdout"], "partial status")
        self.assertIn("TimeoutExpired", record["error"])

    def test_ordinal_and_malformed_selectors_are_rejected_before_execution(self):
        with patch.object(nvlink.subprocess, "run") as run:
            for selector in ("2", "GPU-short", UUID + "," + OTHER, UUID + "\n", None):
                with self.assertRaises(ValueError):
                    nvlink.inspect_nvlink(DEVICES, selector)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
