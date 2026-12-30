# B300 FP8 option: operational smoke

The optional precision mode in
[`torch_quick_reference.py`](../../probes/torch_quick_reference.py) completed
on a shared B300 SXM6 instance with Torch 2.11.0+cu130. The
[sanitized observation](smoke.json) binds the exact probe bytes and retains all
56 event samples from the default BF16 and optional FP8 captures.

Use `--matmul-dtype float8_e4m3fn` for dense E4M3 inputs, BF16 output, scalar
FP32 scales of 1 and `use_fast_accum=False`. The installed private ATen out
interface ran both 2048 and 4096 square GEMMs; their complete constant outputs
matched 256 and 512 respectively. This is limited API/data-pattern sanity, not
general quantization accuracy, an inspected Tensor Core instruction path or FP4
support. The default BF16 mode and both logical-copy cases also passed.
Input conversion is outside the timed GEMM; this scalar-scale path does not
measure per-token/block-scale FP8 or activation-quantization overhead in MoE.

The first controller completed BF16 but rejected its next capture before child
launch: the task script reused a single-use admission guard. That failure is
retained separately. A fresh, single-capture FP8 controller used the same probe
and unchanged guard; BF16 was not replayed. Both successful child groups exited
without forced cleanup and their cooperating locks were released.

Each native capture used fresh three-sample admission, a 16 GiB sampled device
reserve, 32 GiB host reserve, two CPU affinity slots, a 120 s deadline and a 1 GiB
Torch allocator cap. Peak Torch allocation was 603981824 bytes in each process;
the allocator cap is not a full driver/library memory quota. No installation,
source compilation, model download, service or clock-control change was needed.

Device occupancy changed substantially between the captures, and process lists
were empty despite substantial used memory. The timings are **shared-device
diagnostics**, not isolated performance references. No cross-precision speedup,
physical compute/memory ceiling or whole-model benefit is claimed, and no rates
were attached to a hardware handoff. Reuse the method and explicit precision
conditions; qualify matched rates separately when they affect a real decision.

## An observed CUDA path

A separate, single-cycle Torch profiler capture on an idle-admitted B300
completed in 15.76 s. [The sanitized observation](profile-path.json) retains
20 CPU-operation/launch/kernel correlation pairs: ten calls at each shape,
including warmups. All used
`nvjet_sm103_qqtst_128x256_128x6_2x2_2cta_h_bz_TNT` through the Driver API's
`cuLaunchKernelEx`. Looking only for Runtime API launches would miss these.
The input type/stride records confirm E4M3 row-major A, column-major B and BF16
output. This observes this API path; it does not inspect SASS or prove a vLLM
model reaches it. Constant-output sanity remains the same limited check.

The kernel metadata reports 255 registers/thread, 213280 shared-memory bytes
and 256 threads/block. Its `blocks per SM` values are 128/148 and 512/148 for
the two launch grids. In [the pinned Kineto implementation](https://github.com/pytorch/kineto/blob/7a731b6ae01cfc2b1fc75d83a91f84e682e43fd7/libkineto/src/DeviceProperties.cpp#L142-L150),
that field is total grid blocks divided by SM count, not resident blocks.
Estimated occupancy was zero despite completed kernels; keep it as an
estimator output, not measured active warps. Actual residency still needs the
kernel's allocation rules, function settings and applicable occupancy tools.

To reuse the small Linux [profiling worker](profile_path.py) with an existing
Torch installation, first coordinate the selected device and verify headroom;
then use a fresh output directory and an outer timeout:

```sh
CUDA_VISIBLE_DEVICES=GPU-<full-uuid> timeout 120 /existing/python \
  hardware/examples/b300-fp8-reference-smoke-20261230/profile_path.py \
  GPU-<full-uuid> hardware/probes/torch_quick_reference.py \
  /fresh/task-private/profile.json
```

It writes `profile.json` and `trace.json`; the trace can contain private paths
and identifiers, so review it before sharing. GPU activity support must actually
produce kernel events. Kineto availability or a Python package search alone is
insufficient. This capture worked even though the `nvidia.cuda_cupti` namespace
was absent; no package installation was needed. The
[Torch profiler documentation](https://docs.pytorch.org/docs/2.11/profiler.html)
describes the opt-in activities, trace export and shape-tracing overhead.
The published worker differs only in formatting and an import-order comment;
its executable AST matches the captured worker, with both byte hashes retained.

The worker caps Torch tensor allocation at 1 GiB, CPU time at 90 s and each
file at 8 MiB; these are not full device/RSS/storage quotas. The native caller
also used the existing sampled guard and both cooperative locks, checked three
idle samples, retained 16 GiB device/32 GiB host reserves and verified the target
returned to zero used memory with no visible compute processes. An earlier
different-device attempt was rejected at 100% utilization before child launch.
All profiler timings stay diagnostic; neither this capture nor its kernel name
qualifies a performance limit, accumulation implementation or model accuracy.

## Copy activity and byte accounting

CPU-only analysis of the **same retained trace**, with no new GPU capture,
also binds 20 `aten::copy_` calls to Runtime API `cudaMemcpyAsync` and
`Memcpy DtoD` activities: ten calls each at 8 and 256 MiB, including warmups.
[copy-path.json](copy-path.json) retains their correlations and raw durations.
These are memcpy activity records, not the GEMM kernel's resource metadata;
they do not identify a physical copy engine, cache hit or DRAM transaction.

Kineto's `memory bandwidth (GB/s)` uses **one payload** divided by activity
duration, as shown in the [pinned implementation](https://github.com/pytorch/kineto/blob/7a731b6ae01cfc2b1fc75d83a91f84e682e43fd7/libkineto/src/CuptiActivity.cpp#L187-L203).
The quick-reference script instead counts logical read plus write, `2 * bytes`.
For one activity at the same duration, the latter convention is exactly twice
the former. Neither measures physical memory traffic. The
[trace writer](https://github.com/pytorch/kineto/blob/7a731b6ae01cfc2b1fc75d83a91f84e682e43fd7/libkineto/src/output_json.cpp#L590-L602)
converts nanoseconds to microseconds for the JSON duration. This is source-level
field interpretation, not attestation of the wheel's Kineto binary.

The reference's CUDA-event samples span a different interval and exclude
warmups. Do not compare their median with all ten activity durations as if the
timing windows and sample sets matched. Reproduce the offline analysis with
the standard-library-only [reader](analyze_copy_path.py):

```sh
python analyze_copy_path.py /private/trace.json /private/profile.json /fresh/copy-path.json
```

It verifies the trace hash and one-to-one CPU/API/activity matches, and rejects
missing or ambiguous correlations. This observation does not populate a
DRAM-bandwidth handoff or qualify a physical roof.
