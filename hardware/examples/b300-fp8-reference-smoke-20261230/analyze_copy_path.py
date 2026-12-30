"""Read the quick-reference trace; do not turn copy activity into a DRAM roof."""

import hashlib
import json
import math
from pathlib import Path
import sys


def analyze(trace_raw, reference_raw):
    reference = json.loads(reference_raw)
    assert hashlib.sha256(trace_raw).hexdigest() == reference["trace"]["sha256"]
    events = json.loads(trace_raw)["traceEvents"]
    copies = [row for row in reference["results"] if row["operation"] == "Tensor.copy_"]
    assert len(copies) == 2
    groups = []
    for copy in copies:
        size = copy["buffer_bytes"]
        activities = [
            event
            for event in events
            if event.get("cat") == "gpu_memcpy"
            and event["name"] == "Memcpy DtoD (Device -> Device)"
            and event["args"]["bytes"] == size
        ]
        assert len(activities) == reference["warmups"] + reference["repeats"]
        calls = []
        for event in activities:
            args = event["args"]
            (cpu,) = [
                e
                for e in events
                if e.get("cat") == "cpu_op"
                and e["name"] == "aten::copy_"
                and e.get("args", {}).get("External id") == args["External id"]
            ]
            (runtime,) = [
                e
                for e in events
                if e.get("cat") == "cuda_runtime"
                and e.get("args", {}).get("correlation") == args["correlation"]
            ]
            assert runtime["name"] == "cudaMemcpyAsync"
            assert runtime["args"]["External id"] == args["External id"]
            assert cpu["args"]["Input type"][:2] == ["float", "float"]
            assert cpu["args"]["Input Dims"][:2] == [[size // 4], [size // 4]]
            assert cpu["args"]["Input Strides"][:2] == [[1], [1]]
            duration = event["dur"]
            assert math.isfinite(duration) and duration > 0
            payload_gb_s = size / (duration * 1000)
            assert math.isclose(
                args["memory bandwidth (GB/s)"], payload_gb_s, rel_tol=1e-9
            )
            calls.append(
                {
                    "cpu_external_id": args["External id"],
                    "cuda_correlation": args["correlation"],
                    "activity_duration_us": duration,
                    "reported_payload_GB_s": args["memory bandwidth (GB/s)"],
                    "logical_read_plus_write_GB_s_same_duration": 2 * payload_gb_s,
                }
            )
        assert len({c["cpu_external_id"] for c in calls}) == len(calls)
        assert copy["work_per_call"] == 2 * size
        assert copy["rate_formula"] == "2 * buffer_bytes / median_seconds"
        groups.append(
            {
                "buffer_bytes": size,
                "observed_path": "aten::copy_ -> cudaMemcpyAsync -> Memcpy DtoD",
                "calls_including_warmups": calls,
                "cuda_event_sample_ms": copy["samples_ms"],
                "timing_boundary": "Activity durations include warmups; event samples exclude warmups and span a different interval. Do not pair or compare their medians as equivalent measurements.",
            }
        )
    return {
        "status": "COPY_ACTIVITY_PATH_OBSERVED",
        "trace_sha256": hashlib.sha256(trace_raw).hexdigest(),
        "reference_sha256": hashlib.sha256(reference_raw).hexdigest(),
        "device_model": reference["device_properties"]["name"],
        "torch": reference["torch_version"],
        "cuda": reference["cuda_version"],
        "matched_copy_calls": sum(len(g["calls_including_warmups"]) for g in groups),
        "groups": groups,
        "physical_dram_transactions_measured": False,
        "physical_copy_engine_or_cache_attribution": False,
        "scope": "Correlated memcpy activity and byte-accounting conventions only; neither a compute-kernel residency record nor a calibrated memory ceiling. Profiler timings stay diagnostic.",
    }


if __name__ == "__main__":
    trace, reference, output = map(Path, sys.argv[1:])
    result = analyze(trace.read_bytes(), reference.read_bytes())
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
