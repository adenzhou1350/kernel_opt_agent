#!/usr/bin/env python3
"""Probe Nsight Compute counter access and archive the exact result."""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
from datetime import datetime, timezone
from pathlib import Path


METRICS = (
    "gpu__time_duration.sum",
    "sm__throughput.avg.pct_of_peak_sustained_elapsed",
    "dram__throughput.avg.pct_of_peak_sustained_elapsed",
)


def observed_kernels(stdout):
    """Count raw CSV launches with all requested finite, nonnegative metrics.

    Successful tool exit, runner output and a CSV header are not observations.
    Never combine partial metrics from different processes, devices or launches.
    Unrecognized output remains inconclusive; no profiler settings are changed.
    """
    required = {"ID", "Process ID", "Device", "Kernel Name", "Metric Name", "Metric Value"}
    header, groups, invalid = None, {}, set()
    for line in stdout.splitlines():
        try:
            row = next(csv.reader([line], strict=True))
        except (csv.Error, StopIteration):
            continue
        if required.issubset(row) and len(set(row)) == len(row):
            header = row
            continue
        if header is None or len(row) != len(header):
            continue
        values = dict(zip(header, row))
        key = tuple(values[name].strip() for name in ("ID", "Process ID", "Device", "Kernel Name"))
        metric = values["Metric Name"].strip()
        if not all(key) or not key[0].isascii() or not key[0].isdigit() or metric not in METRICS:
            continue
        try:
            value = float(values["Metric Value"].replace(",", ""))
        except ValueError:
            invalid.add(key)
            continue
        if not math.isfinite(value) or value < 0:
            invalid.add(key)
            continue
        metrics = groups.setdefault(key, set())
        if metric in metrics:
            invalid.add(key)
        metrics.add(metric)
    return sum(set(METRICS).issubset(metrics) and key not in invalid for key, metrics in groups.items())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ncu", default="ncu")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if not args.command:
        raise ValueError("a target command is required after --output")
    profiler_command = [
        args.ncu, "--metrics", ",".join(METRICS), "--csv", "--page", "raw",
        "--print-metric-name", "name",
        "--clock-control", "none", "--cache-control", "none",
        "--pipeline-boost-state", "dynamic",
        "--launch-count", "1", *args.command,
    ]
    completed = subprocess.run(profiler_command, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    combined = completed.stdout + "\n" + completed.stderr
    kernels = observed_kernels(completed.stdout)
    if "ERR_NVGPUCTRPERM" in combined:
        status = "DENIED"
    elif completed.returncode == 0 and "==ERROR==" not in combined and kernels:
        status = "AVAILABLE"
    else:
        status = "INCONCLUSIVE"
    result = {
        "schema_version": "ncu-counter-access-probe-v2",
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "returncode": completed.returncode,
        "command": profiler_command,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "required_metrics": list(METRICS),
        "observed_kernels_with_required_metrics": kernels,
        "interpretation": "AVAILABLE means the requested metrics were observed for a reached kernel in this execution only, not every metric/device, stable performance, authenticity or future permission. Tool installation, numerical correctness and counter permission are separate capabilities. Historical v1 AVAILABLE records did not require metric rows.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"output": str(args.output), "status": status}, sort_keys=True))


if __name__ == "__main__":
    main()
