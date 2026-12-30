#!/usr/bin/env python3
"""Analyze interleaved baseline/candidate GPU samples by pair."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import random
import statistics
from pathlib import Path

from deterministic_output_parity import digest, validate_parity_result


def quantile(values, fraction):
    ordered = sorted(values)
    return ordered[round((len(ordered) - 1) * fraction)]


def read_pairs(raw, baseline, candidate):
    """Read one timing snapshot without overwriting selected observations."""
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    columns = reader.fieldnames or []
    if any(columns.count(key) != 1 for key in ("pair", "candidate", "duration_us")):
        raise ValueError("CSV requires unique pair, candidate and duration_us columns")
    pairs, ignored = {}, 0
    for row in reader:
        arm = row["candidate"]
        if not isinstance(arm, str) or not arm.strip():
            raise ValueError("CSV candidate arm must be nonempty")
        if arm not in (baseline, candidate):
            ignored += 1
            continue
        pair = row["pair"]
        if not isinstance(pair, str) or not pair.strip():
            raise ValueError("CSV selected pair ID must be nonempty")
        try:
            duration = float(row["duration_us"])
        except (TypeError, ValueError):
            raise ValueError("duration_us must be positive finite") from None
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("duration_us must be positive finite")
        values = pairs.setdefault(pair, {})
        if arm in values:
            raise ValueError(f"duplicate selected observation: pair={pair!r}, arm={arm!r}")
        values[arm] = duration
    return pairs, ignored


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, required=True, help="CSV: pair,candidate,duration_us"
    )
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bootstrap", type=int, default=20000)
    parser.add_argument(
        "--parity-result",
        type=Path,
        required=True,
        help="reproducible deterministic-output-parity-result-v1",
    )
    args = parser.parse_args()
    if args.bootstrap <= 0:
        parser.error("--bootstrap must be positive")
    if not args.baseline.strip() or not args.candidate.strip() or args.baseline == args.candidate:
        parser.error("baseline and candidate must be distinct nonempty arms")
    parity = validate_parity_result(args.parity_result)
    if parity["baseline_arm"] != args.baseline:
        raise ValueError("parity result baseline_arm mismatch")
    if parity["candidate_arm"] != args.candidate:
        raise ValueError("parity result candidate_arm mismatch")
    if not parity["performance_evaluation_allowed"]:
        raise ValueError(
            "deterministic output parity failed; performance comparison is forbidden"
        )
    raw_input = args.input.read_bytes()
    pairs, ignored_rows = read_pairs(raw_input, args.baseline, args.candidate)
    complete_ids = [
        key for key, values in pairs.items()
        if args.baseline in values and args.candidate in values
    ]
    incomplete = [
        {"pair": key, "missing_arms": [arm for arm in (args.baseline, args.candidate) if arm not in values]}
        for key, values in pairs.items()
        if args.baseline not in values or args.candidate not in values
    ]
    complete = [pairs[key] for key in complete_ids]
    if len(complete) < 3:
        raise ValueError("at least three complete pairs are required")
    deltas = [values[args.candidate] - values[args.baseline] for values in complete]
    improvements = [-value for value in deltas]
    rng = random.Random(20260826)
    boot = [
        statistics.median(rng.choices(deltas, k=len(deltas)))
        for _ in range(args.bootstrap)
    ]
    lo, hi = quantile(boot, 0.025), quantile(boot, 0.975)
    if incomplete:
        decision = "INCONCLUSIVE"
        reason = "selected-arm pairs are incomplete; complete-pair statistics alone cannot settle the comparison"
    elif hi < 0:
        decision = "ACCEPT"
        reason = "candidate is faster and paired bootstrap percentile interval excludes zero"
    elif lo > 0:
        decision = "REJECT"
        reason = "candidate is slower and paired bootstrap percentile interval excludes zero"
    else:
        decision = "INCONCLUSIVE"
        reason = "paired bootstrap percentile interval crosses zero"
    result = {
        "schema_version": "paired-comparison-v2",
        "input": {"path": str(args.input), "sha256": hashlib.sha256(raw_input).hexdigest()},
        "baseline": args.baseline,
        "candidate": args.candidate,
        "complete_pairs": len(complete),
        "complete_pair_ids": complete_ids,
        "incomplete_pairs": incomplete,
        "ignored_rows": ignored_rows,
        "delta_semantics": "candidate_us - baseline_us; negative is faster",
        "median_delta_us": statistics.median(deltas),
        "median_improvement_us": statistics.median(improvements),
        "candidate_win_rate": sum(value < 0 for value in deltas) / len(deltas),
        "bootstrap_median_delta_p025_us": lo,
        "bootstrap_median_delta_p975_us": hi,
        "correctness": "PASS",
        "deterministic_output_parity": {
            "path": str(args.parity_result),
            "sha256": digest(args.parity_result),
        },
        "decision": decision,
        "reason": reason,
        "raw_paired_deltas_us": deltas,
        "bootstrap": {
            "statistic": "median paired delta", "resamples": args.bootstrap, "seed": 20260826,
            "percentiles": [0.025, 0.975],
            "quantile_rule": "sorted values at round((resamples-1)*p), Python ties-to-even",
        },
        "limitations": [
            "Matched pairs, representative sampling and timing scope are supplied by the caller, not verified by output parity.",
            "Intervals resample observed complete paired deltas; temporal correlation, selection and multiple testing are not modeled. Coverage is not independently calibrated.",
            "Incomplete selected-arm pairs block a conclusive decision; their absence cannot be treated as random by this tool.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n")
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "decision",
                    "reason",
                    "median_delta_us",
                    "candidate_win_rate",
                )
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
