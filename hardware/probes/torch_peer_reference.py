#!/usr/bin/env python3
"""Opt-in two-device Torch copy reference, not a physical interconnect roof.

Requires reviewed live device admission and an outer timeout/resource guard.
CUDA_VISIBLE_DEVICES must contain exactly the two --devices full UUIDs in order.
Keep torch_quick_reference.py beside this file. No installs or control changes.
"""

import argparse
import json
import os
from pathlib import Path
import time

from torch_quick_reference import COPY_BYTES, MEMORY_BUDGET, normalize_uuid, summarize

WARMUPS, REPEATS = 3, 8


def validate_devices(devices, environment):
    if len(devices) != 2:
        raise ValueError("Exactly two full GPU UUIDs are required")
    selected = [normalize_uuid(x, require_prefix=True) for x in devices]
    if len(set(selected)) != 2:
        raise ValueError("Devices must be distinct")
    if environment.get("CUDA_VISIBLE_DEVICES") != ",".join(devices):
        raise ValueError("CUDA_VISIBLE_DEVICES must match the two UUIDs in order")
    return selected


def copy_once(torch, source, target, source_index, target_index, marker):
    # An untimed changing byte detects a stale destination after repeated copies.
    source[0] = marker
    torch.cuda.synchronize(source_index)
    torch.cuda.synchronize(target_index)
    began = time.perf_counter_ns()
    target.copy_(source, non_blocking=True)
    torch.cuda.synchronize(source_index)
    torch.cuda.synchronize(target_index)
    milliseconds = (time.perf_counter_ns() - began) / 1_000_000
    if target[0].item() != marker:
        raise RuntimeError("Peer copy changing-byte sanity failed")
    return milliseconds


def run_probe(torch, devices):
    selected = validate_devices(devices, os.environ)
    if torch.cuda.device_count() != 2:
        raise RuntimeError("Exactly two CUDA devices must be visible")
    properties = [torch.cuda.get_device_properties(i) for i in range(2)]
    if [normalize_uuid(getattr(p, "uuid", "")) for p in properties] != selected:
        raise RuntimeError("Torch ordinal-to-UUID mapping does not match")
    for i, j in ((0, 1), (1, 0)):
        if not torch.cuda.can_device_access_peer(i, j):
            raise RuntimeError("Peer access unavailable; no fallback measurement")
        if torch.cuda.mem_get_info(i)[0] < 768 * 1024**2:
            raise RuntimeError("Each device needs at least 768 MiB free")
        torch.cuda.reset_peak_memory_stats(i)

    results = []
    with torch.inference_mode():
        for size in COPY_BYTES:
            buffers = [
                torch.full((size,), 17, dtype=torch.uint8, device=f"cuda:{i}")
                for i in range(2)
            ]
            samples = {(0, 1): [], (1, 0): []}
            for repeat in range(WARMUPS + REPEATS):
                directions = ((0, 1), (1, 0)) if repeat % 2 == 0 else ((1, 0), (0, 1))
                for source, target in directions:
                    elapsed = copy_once(
                        torch,
                        buffers[source],
                        buffers[target],
                        source,
                        target,
                        repeat * 2 + source + 1,
                    )
                    if repeat >= WARMUPS:
                        samples[source, target].append(elapsed)
            for buf in buffers:
                if not bool(torch.all(buf[1:] == 17).item()):
                    raise RuntimeError("Peer copy constant-tail sanity failed")
            for (source, target), values in samples.items():
                result = summarize(
                    values,
                    size,
                    "bytes/s",
                    "payload_bytes / median_host_window_seconds",
                )
                result.update(
                    source_uuid=selected[source],
                    target_uuid=selected[target],
                    payload_bytes=size,
                    operation="cross-device Tensor.copy_",
                    dtype="uint8",
                )
                results.append(result)
            del buffers
    peak = [torch.cuda.max_memory_allocated(i) for i in range(2)]
    if any(x >= MEMORY_BUDGET for x in peak):
        raise RuntimeError("Probe exceeded its <1 GiB allocated-memory budget per GPU")
    return {
        "status": "empirical_reference",
        "device_uuids": selected,
        "device_names": [p.name for p in properties],
        "torch_version": str(torch.__version__),
        "cuda_version": torch.version.cuda,
        "peer_access_observed_both_directions": True,
        "warmups_per_direction": WARMUPS,
        "samples_per_direction": REPEATS,
        "order": "alternating A-B/B-A first; four measured rounds in each order",
        "timing": "host perf_counter_ns around copy_ and synchronize on both devices",
        "sanity": "changing first byte after each copy, full constant-17 tail at each size",
        "peak_allocated_bytes_per_device": peak,
        "results": results,
        "limitations": "Sequential one-way payload rates include host/synchronization overhead, "
        "cache and runtime effects. No profiler/counter transport attribution, physical NVLink/PCIe "
        "ceiling, simultaneous bidirectional or collective rate, confidence interval or general data validation.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--devices", nargs=2, required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    validate_devices(args.devices, os.environ)
    output = Path(args.output)
    if output.exists() or output.is_symlink() or not output.parent.is_dir():
        raise ValueError("Output needs an existing parent and a fresh nonsymlink path")
    with output.open("x", encoding="utf-8") as stream:
        import torch

        result = run_probe(torch, args.devices)
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
