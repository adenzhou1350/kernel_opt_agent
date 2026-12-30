import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

PROBES = Path(__file__).resolve().parents[1] / "hardware/probes"
sys.path.insert(0, str(PROBES))
try:
    SPEC = importlib.util.spec_from_file_location(
        "torch_peer_reference", PROBES / "torch_peer_reference.py"
    )
    probe = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(probe)
finally:
    sys.path.remove(str(PROBES))
DEVICES = [
    "GPU-12345678-1234-5678-1234-567812345678",
    "GPU-87654321-4321-8765-4321-876543218765",
]


class PeerReferenceTests(unittest.TestCase):
    def test_exact_distinct_order_and_fresh_output(self):
        env = {"CUDA_VISIBLE_DEVICES": ",".join(DEVICES)}
        self.assertEqual(probe.validate_devices(DEVICES, env), DEVICES)
        for devices, visible in (
            (DEVICES[:1], DEVICES[0]),
            ([DEVICES[0]] * 2, ",".join([DEVICES[0]] * 2)),
            (["0", "1"], "0,1"),
            (DEVICES, ",".join(reversed(DEVICES))),
            (DEVICES, ",".join(DEVICES) + ",0"),
        ):
            with (
                self.subTest(devices=devices, visible=visible),
                self.assertRaises(ValueError),
            ):
                probe.validate_devices(devices, {"CUDA_VISIBLE_DEVICES": visible})
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "keep.json"
            output.write_text("keep")
            with patch.dict(os.environ, env), self.assertRaises(ValueError):
                probe.main(["--devices", *DEVICES, "--output", str(output)])
            self.assertEqual(output.read_text(), "keep")

    def test_mapping_and_peer_access_reject_before_allocations(self):
        for count, uuids, peer in (
            (1, DEVICES, True),
            (2, DEVICES[::-1], True),
            (2, [DEVICES[0], ""], True),
            (2, DEVICES, False),
        ):
            cuda = SimpleNamespace(
                device_count=Mock(return_value=count),
                get_device_properties=Mock(
                    side_effect=[SimpleNamespace(uuid=u) for u in uuids]
                ),
                can_device_access_peer=Mock(return_value=peer),
            )
            torch = SimpleNamespace(cuda=cuda, full=Mock())
            with patch.dict(os.environ, {"CUDA_VISIBLE_DEVICES": ",".join(DEVICES)}):
                with self.assertRaises((RuntimeError, ValueError)):
                    probe.run_probe(torch, DEVICES)
            torch.full.assert_not_called()

    def test_copy_window_synchronizes_both_sides_and_detects_stale_target(self):
        trace = []

        class Tensor:
            def __init__(self):
                self.value = 0

            def __setitem__(self, i, value):
                self.value = value
                trace.append("stamp")

            def __getitem__(self, i):
                return SimpleNamespace(item=lambda: self.value)

            def copy_(self, other, non_blocking):
                self.value = other.value
                trace.append(("copy", non_blocking))

        torch = SimpleNamespace(
            cuda=SimpleNamespace(synchronize=lambda i: trace.append(("sync", i)))
        )
        source, target = Tensor(), Tensor()
        with patch.object(
            probe.time, "perf_counter_ns", side_effect=[1_000_000, 3_000_000]
        ):
            self.assertEqual(probe.copy_once(torch, source, target, 0, 1, 7), 2)
        self.assertEqual(
            trace,
            [
                "stamp",
                ("sync", 0),
                ("sync", 1),
                ("copy", True),
                ("sync", 0),
                ("sync", 1),
            ],
        )
        target.copy_ = Mock()
        with (
            patch.object(probe.time, "perf_counter_ns", side_effect=[1, 100]),
            self.assertRaises(RuntimeError),
        ):
            probe.copy_once(torch, source, target, 0, 1, 8)

    def test_reverse_peer_support_is_required_before_allocations(self):
        cuda = SimpleNamespace(
            device_count=Mock(return_value=2),
            get_device_properties=Mock(
                side_effect=[SimpleNamespace(uuid=u) for u in DEVICES]
            ),
            can_device_access_peer=Mock(side_effect=[True, False]),
            mem_get_info=Mock(return_value=(2 * 1024**3, 4 * 1024**3)),
            reset_peak_memory_stats=Mock(),
        )
        torch = SimpleNamespace(cuda=cuda, full=Mock())
        with patch.dict(os.environ, {"CUDA_VISIBLE_DEVICES": ",".join(DEVICES)}):
            with self.assertRaisesRegex(RuntimeError, "Peer access unavailable"):
                probe.run_probe(torch, DEVICES)
        self.assertEqual(cuda.can_device_access_peer.call_args_list[0].args, (0, 1))
        self.assertEqual(cuda.can_device_access_peer.call_args_list[1].args, (1, 0))
        torch.full.assert_not_called()

    def test_payload_rate_is_not_double_counted(self):
        result = probe.summarize([1, 3, 2], 8 * 1024**2, "bytes/s", "payload")
        self.assertEqual(result["rate_per_second"], 8 * 1024**2 / 0.002)
        self.assertEqual(probe.REPEATS % 2, 0)


if __name__ == "__main__":
    unittest.main()
