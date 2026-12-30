# Hardware-aware optimization, without a new workflow bureaucracy

The useful target is a **conditional performance envelope**, not a universal
score for a card. A workload fixes precision, numerical requirements, shapes,
layout, algorithm freedom and execution mode. An architecture names resources;
it does not by itself supply their attainable rates for that workload.

## Start with discovery

```sh
python scripts/kernel_opt.py hardware-profile inspect --output runs/device-profile.json
```

This new command only queries NVIDIA management metadata and locates installed
tools. It does not import Torch, initialize a CUDA workload, compile a device
query, install dependencies, change clocks or connect to remote machines. It
works without a GPU framework; unavailable driver fields stay unknown. It uses
reported device indices and UUIDs, not row order. Inventory is neither a
calibration nor permission to run on an apparently idle GPU. An unsupported
vendor reports unavailable; AMD/Intel adapters are not implemented yet.

For a new NVIDIA device, opt into richer metadata and a portable handoff:

```sh
python scripts/kernel_opt.py hardware-profile inspect --cuda --topology \
  --output runs/new-card/profile.json
python scripts/kernel_opt.py hardware-profile handoff \
  --profile runs/new-card/profile.json --output runs/new-card/HARDWARE.md
```

On a multi-device host, add `--device GPU-<exact-UUID>` to `handoff`; never guess
from row order or a CUDA ordinal. Give a fresh agent **both `HARDWARE.md` and
`profile.json`**, plus the operator/model task. No previous chat is required.
Use `handoff --format json` for a programmatic consumer.

- `--cuda` uses the installed CUDA Driver API in a child process with a 10-second
  timeout. It initializes the driver but creates no context, allocation or
  kernel and does not compile or import Torch. It queries SM count, warp width,
  L2, shared-memory/register limits, thread/block limits, memory bus width,
  reported clocks and selected capability flags. Missing attributes remain null.
- `--topology` queries `nvidia-smi topo -m`, checking GPU index/UUID identities
  before and after. It reports GPU/NIC relationship labels and available CPU/NUMA
  affinities, not link throughput. NIC labels are not independently verified
  NIC identities. Unsupported Windows/container output remains unknown.
- Driver attributes join by UUID-v2 only. This is a reported device/instance,
  not proof of a full physical GPU; a legacy UUID or mismatched MIG identity
  cannot silently contribute physical-parent capacities. Virtualization and
  visibility restrictions may limit what can be observed.

- On Linux, `--cuda` also reads available proc/sysfs metadata: kernel UUID at
  the same PCI address, PCIe link speed/width and NUMA node, and RDMA port state
  and advertised rate. It separately inventories up to 128 entries under
  `/dev/infiniband` in the current namespace, preserving absent, unavailable and
  truncated observations. Entries are classified from metadata without following
  entry symlinks or opening devices; a regular file named `uverbs0` is not a verbs
  device. Sysfs ports can be visible while a container has no device nodes.
  Even character-device presence does not prove permission/cgroup access,
  ABI compatibility, registration or effective transport. Verbs/runtime checks
  remain an explicit next step for a communication workload, not an automatic
  context or transfer during inventory.
  It records the loaded CUDA driver library path. A
  kernel/user-space UUID difference is a mapping question (for example a proxy
  or partition), not proof of a broken device. Keep the runtime observations,
  but resolve the mapping before calling them physical-card capacities.

The capacity table separates default and opt-in shared memory per block from
the per-SM budget, and exposes register/block and resident-block/SM limits.
An opt-in device limit is not the function's default dynamic allowance:
static shared memory plus the configured dynamic ceiling must fit within it.
See [CUDA 13.2 `cuFuncSetAttribute`](https://docs.nvidia.com/cuda/archive/13.2.0/cuda-driver-api/group__CUDA__EXEC.html).
Discovery changes no function setting. Missing fields stay unknown; occupancy
still needs the compiled kernel's resources and applicable allocation rules.

The topology parser accepts color-only ANSI decoration and common mlx5/irdma
NIC names, preserves the raw output, and gives the matrix query up to 10 seconds
(identity queries stay bounded at 2 seconds). Unsupported terminal controls,
incomplete/asymmetric matrices, or NVLink labels on NIC edges fail closed to
unknown topology. No retry/install loop is needed to discover this limitation.
PCIe negotiated GT/s, NVLink labels and RDMA port Gb/s are not application
bandwidth and do not prove that a transport path is usable.

When Linux sysfs identifies the same PCI endpoint and GPU UUID, the handoff
also shows raw PCIe line-rate limits in each direction. It applies
`GT/s × lanes × 10^9 / 8` to each complete current or maximum field pair
separately. A 5090 captured at 2.5 GT/s ×16 has a 5 GB/s raw capture-time
limit. Its reported endpoint capability of 32 GT/s ×16 gives 64 GB/s raw.
The capture can change with link state. The maximum describes this endpoint,
while an upstream bridge or root port may have a lower limit. Both figures
exclude deductions for encoding, FLIT overhead and transaction headers.
Keep actual DMA payload throughput in the empirical measurements.
[PCI-SIG raw rate convention](https://pcisig.com/what-bit-rates-does-pcie-50-specification-support-and-how-does-it-compare-prior-pcie-generations)
and [PCIe 6.0 framing](https://pcisig.com/pci-express-6.0-specification).

When an optimization depends on NVLink, the installed management tool can add
passive detail without launching a CUDA workload. Select one exact UUID and
check `nvidia-smi nvlink --help` before using version-dependent queries:

```sh
nvidia-smi nvlink --status --id GPU-<exact-UUID>
nvidia-smi nvlink --capabilities --id GPU-<exact-UUID>
nvidia-smi nvlink --pcibusid --id GPU-<exact-UUID>
nvidia-smi nvlink --getLinkWidth --id GPU-<exact-UUID>
```

Retain the original output, command/version and before/after device mapping.
[NVIDIA documents](https://docs.nvidia.com/deploy/nvidia-smi/index.html#nvlink)
that status reports active links' bandwidth; it is not a timed application
transfer. Keep that reported value/unit separate from an empirical rate, and
establish its direction, overhead and shared-fabric assumptions before deriving
an aggregate bound. A peer-access capability is not proof that a caller uses it.
Remote addresses such as `FFFFFFFF:FF:FF.0` do not identify a GPU peer; leave the
remote endpoint unknown rather than inventing direct GPU-to-GPU wiring.

A B300 SXM6 check with driver 595.71.05 returned 18 active status entries at
53.125 GB/s and `Full` link width, but only placeholder remote addresses. Its
bandwidth-mode query returned not-supported; NVIDIA deprecates that interface
for Blackwell and newer devices. This is query-behavior evidence, not measured
collective bandwidth or a reason to reinstall the runtime. The newer
`--dataRate` query accounts for FEC overhead, but must not be assumed available
when installed help omits it. No clocks, modes, widths or counters need changing
for discovery. `hardware-profile --topology` captures the matrix only. To include
passive per-link status and remote PCI observations for one exact UUID, use:

```sh
python scripts/kernel_opt.py hardware-profile inspect --nvlink GPU-<exact-UUID> \
  --output runs/new-card/profile.json
```

This opt-in checks the management inventory before and after the queries and
retains tool version, installed help and command outputs. Unsupported text or an
identity mismatch stays unknown. It does not set controls or read/reset traffic
counters. The handoff summarizes reported links; per-link rates retain their
original units in the JSON. Placeholder remote PCI addresses remain null, and
even a real PCI address does not establish a GPU peer. These observations never
become automatic `handoff --rates` evidence or an aggregate throughput bound.

The public CLI at `a53f18c` was also exercised end to end on an eight-device
B300 SXM6 container on December 30: `inspect --cuda --topology --nvlink` captured
all eight management/Driver API UUIDs in agreement, followed by both handoff
formats from the same profile. The selected instance reported 148 SMs,
132644864 bytes of L2, 233472 bytes of shared memory per SM and 18 active NVLinks.
These are instance observations, not universal B300 constants or measured rates.
The same namespace exposed 13 RDMA sysfs ports but no `/dev/infiniband` directory;
CUDA compiler/profiler tools were absent from PATH. Driver-only discovery still
worked. This does not establish verbs access, a complete build environment or
the absence of those capabilities on the physical host. Keep the captured JSON
and generated brief together; neither is a workload or transport qualification.

The older `hardware-discover` tool can compile its CUDA device-property helper;
it is not required for this first-layer handoff.

## What the first layer hands to the next layer

The brief separates three things: **queried capacities**, **supplied performance
evidence**, and **decision-dependent unknowns**. It includes a generic logical
resource hierarchy, but does not pretend to discover the physical SM-to-L2
wiring, slice arbitration, cache mapping/replacement policy, or every execution
unit's service rate. These are not all exposed by a vendor API.

The first layer is useful when a new agent can identify its target, cite where a
parameter came from, tell which quantities are still unknown, and select the
cheapest informative next experiment. Filling the capacity checklist does not
mean the chip is fully understood or an optimum has been established. No new
phase gate, approval document or mandatory exhaustive calibration is required.

For a numerical bound, the next layer must still establish the workload's
unavoidable work and applicable upper capacities. Obtain architecture-specific
instruction/precision information from official sources, and measure only the
relevant service curves and coupled-resource behavior. A theoretical bound is
conditional on the algorithm/numerical/clock assumptions; it is not necessarily
attainable. Measured best-known rates give useful targets, not physical proofs.

If these sources or calibrations already exist, `handoff --rates FILE` can carry
them forward. The JSON object binds `device_uuid` and `profile_sha256` and has a
`rates` list. Each entry contains:

- `resource`, positive `value`, and `unit` (`bytes/s`, `FLOP/s`, `instructions/s`,
  or `us` for an empirical latency).
- `kind`: `documented_upper` or `empirical_reference`.
- Nonempty `conditions`, `evidence`, and `uncertainty` strings. Record exact
  precision, dense/sparse mode, clock regime, cache/working set, concurrency,
  runtime and reproduction/raw-sample reference as applicable.

The tool validates the binding and basic fields, **not the truth or applicability
of those sources**. It does not fetch references, derive bandwidth from nominal
clock/bus width, turn a measurement into a physical upper bound, or automatically
feed unverified rates into an optimum calculation. Profiles and briefs are
snapshots; recheck identity/runtime/load before execution.

## Calibrate only what can change the next decision

1. Inspect devices and existing runtimes before installing anything. Reuse a
   compatible runtime; otherwise use a task-private environment and build cache.
   Group compatible driver/runtime/architecture combinations, not one global
   environment for every framework or a new environment for every operator.
2. On an authorized, freshly idle device with coordinated allocation, measure a
   small relevant portfolio: bandwidth vs working-set size, precision/shape-
   matched GEMM, reductions, or launch/dependency latency. Do not run an exhaustive
   instruction suite merely because a device is new.
3. Retain warmup and repeated raw samples, output checks, working-set/cache state,
   launch geometry, eager/graph mode, software versions and power/clock/load
   observations. A cache-resident copy rate is not DRAM bandwidth; GEMM FLOP/s is
   not a universal compute ceiling. Do not label logical read+write bytes as
   measured DRAM transactions without evidence at that boundary.
4. Fit shape/size-conditioned service curves using `service-curve-fit` when useful.
   They are empirical references, not physical limits. Recheck a small canary
   after runtime, power, clock or device changes before reusing cached results.
5. Map the real model's reached operator shapes onto these references. Prioritize
   the largest plausible whole-workload improvement, implement one hypothesis,
   and compare paired correct production runs. An optimization can change the
   bottleneck: update the model rather than blindly accumulating speedups.

`service-curve-fit-v2` fits OLS to per-x median timings. Each bootstrap replicate
resamples the original number of timings within every x group, recomputes its
median, then refits that same statistic. The output states the seed, percentile
convention and independence assumption. Singleton groups cannot estimate repeat
variability; two x values and a perfect fit do not validate a linear law.
Paired or autocorrelated timing series need a matching resampling design, and
these conditional percentile intervals are neither coverage guarantees nor
hardware ceilings. See the [SciPy bootstrap method description](https://docs.scipy.org/doc/scipy-1.15.3/reference/generated/scipy.stats.bootstrap.html)
for the same-size-resample/statistic distinction; this tool uses the standard
library, not SciPy's default BCa interval. Historical v1 files remain unchanged:
their slope percentiles used one raw observation per x, rather than resampled
medians, and must not be interpreted as v2 uncertainty estimates.

For a cheap first reference, an optional existing-Torch example is included:

```sh
CUDA_VISIBLE_DEVICES=GPU-<full-uuid> timeout 120 /existing/env/bin/python \
  hardware/probes/torch_quick_reference.py --device GPU-<full-uuid> \
  --output /fresh/task-private/reference.json
```

The caller must check current load/processes, coordinate exclusive use, and
record pre/post identity, clocks and power conditions. The output parent must
already exist. The probe checks Torch's actual UUID before allocations and uses
less than 1 GiB of allocated tensors: 8/256 MiB FP32 copy buffers and BF16 square
GEMMs of size 2048/4096, each with 3 warmups and 7 synchronized event samples.
It records raw samples, constant-input sanity and runtime/precision policy.
Use `--matmul-dtype float8_e4m3fn` to replace only the GEMMs with dense E4M3
inputs and BF16 output: row-major A, column-major B, scalar FP32 scales of 1,
and `use_fast_accum=False`. This requires the installed Torch's private
`aten._scaled_mm.out` interface; missing support fails without a BF16 fallback.
The API policy is recorded, but the selected kernel/instructions are not inspected.
Input conversion is outside the timed GEMM. Scalar-scale results do not describe
per-token/block-scale FP8 kernels or their activation-quantization cost.
This is neither an FP4 reference nor general quantization-accuracy validation.
Use `--input-pattern rademacher` with either GEMM dtype for a fixed-seed
nonconstant check: A contains +/-1/8 and B contains +/-1/4. After timing, it compares
the final BF16 output tensor against a TF32-disabled FP32 GEMM, then restores the caller's
TF32/reduction policy. Input generation and the reference are outside the
timed operation. The chosen dyadic products and these reduction sizes are
exact in FP32; the final BF16 rounding is part of the comparison. This limited
alphabet and two shapes do not establish general numerical accuracy or a peak.
The [B300 seeded-input checks](examples/b300-seeded-reference-20261231/README.md)
retain separate native FP8/BF16 numerical and path observations with their scopes.
It does not install, compile source, profile, change clocks, or reserve resources.
A failed attempt can leave an empty output file; use a new path for another run.
An empty process list alone does not prove idleness: visibility can be restricted
inside a container. Check utilization and memory as well, and skip a busy or
ambiguous device rather than altering its services or isolation.

This is a narrow empirical reference, not a stress test, physical bandwidth
measurement, numerical qualification, full service curve or upper bound. A
small working set may be cache-resident, but that does not establish which cache
served it; large logical copy traffic is not automatically DRAM transactions.
Use a matched operator probe next only if its answer changes a decision.
`hardware-profile` never launches calibration or installs an environment.

The [B300 existing-runtime example](examples/b300-quick-reference-20261230/README.md)
retains one completed copy/BF16-GEMM probe and its raw samples. It illustrates
UUID-bound empirical handoff, observed clock drift and the difference between
logical copy traffic and a physical memory-bandwidth claim. Reuse its method
and conditions; do not treat its four rates as universal device capacities.
The separate [B300 FP8 operational smoke](examples/b300-fp8-reference-smoke-20261230/README.md)
checks the optional API and default mode on an occupied device. Its diagnostic
timings do not qualify isolated rates or a cross-precision speedup.
Its separate [profiled-path example](examples/b300-fp8-reference-smoke-20261230/README.md#an-observed-cuda-path)
shows CPU/Driver-API/kernel correlation and launch-resource metadata. It also
demonstrates why Kineto's grid-average `blocks per SM` must not be read as
concurrent residency; profiler estimates remain distinct from measured activity.
The same trace's [copy-path analysis](examples/b300-fp8-reference-smoke-20261230/README.md#copy-activity-and-byte-accounting)
maps local copies to memcpy activities and distinguishes the profiler's one-payload
byte convention from the probe's logical read-plus-write convention. Neither
supplies measured physical DRAM transactions or a memory ceiling.

The [real FP8 model example](examples/b300-real-fp8-shapes-20261231/README.md)
connects a verified checkpoint to its selected linear backend and correlated
prefill/decode calls. Its small rectangular GEMMs and per-token quantization
show why square-reference rates cannot be transferred directly to model calls.
It retains a default-attention dependency failure and the explicit diagnostic
configuration rather than presenting a fallback as default-serving success.
Its [compiled follow-up](examples/b300-real-fp8-shapes-20261231/README.md#the-normal-compiler-already-fuses-most-of-this-work)
shows observed native-expression fusion with custom fusion flags disabled;
inspect generated work rather than using those flags as a missing-fusion test.

For an explicitly authorized two-GPU transfer question, the optional
[`torch_peer_reference.py`](probes/torch_peer_reference.py) requires exactly two
ordered full UUIDs and observes peer access in both directions before allocating:

```sh
CUDA_VISIBLE_DEVICES=GPU-<source-uuid>,GPU-<target-uuid> timeout 120 /existing/python \
  hardware/probes/torch_peer_reference.py \
  --devices GPU-<source-uuid> GPU-<target-uuid> \
  --output /fresh/task-private/peer.json
```

Keep `torch_quick_reference.py` beside it. Coordinate both devices, retain live
load/process/topology/clock observations and use an outer timeout/resource
guard. The probe uses 8/256 MiB uint8 buffers, three warmups and eight samples
per direction, alternating which direction runs first. It checks a changing
first byte and the complete constant tail, with <1 GiB peak Torch allocation
per GPU. This limited pattern is not general memory-copy validation.

Rates count **one payload**, not the local-copy read+write convention. Timing
covers the host `copy_` call and synchronization on both devices; it includes
runtime/host and cache effects. [Torch supports cross-GPU copy operations](https://docs.pytorch.org/docs/stable/notes/cuda.html#cuda-semantics),
but peer access and an NVLink topology label do not attribute a measured route
or establish a physical link ceiling. These are sequential one-way results,
not simultaneous bidirectional, NCCL or aggregate-fabric bandwidth. A shared
device smoke can check operation/UUID mapping, but its timings do not qualify
an isolated performance baseline. Retain that distinction and do not attach
peer-copy rates to the handoff's single-device DRAM-bandwidth field.
The [B300 shared-device smoke](examples/b300-peer-copy-smoke-20261230/README.md)
verifies probe operation and retains the incomplete process-visibility caveat;
its diagnostic timings are not qualified isolated rates.

## Reuse at the right scope

Cache three different things rather than rediscovering everything each time:

1. **Architecture knowledge:** official instruction, precision, memory hierarchy
   and scheduling semantics, keyed by vendor/architecture/document revision.
   Reuse as a starting point, not a substitute for the SKU's queried capacities.
2. **Device/host snapshot:** UUID and partition identity, actual SM/cache/memory
   limits, driver, visibility and PCIe/NUMA/NIC topology. Query on first contact
   and recheck cheap identities after host/runtime/allocation changes.
3. **Measured reference:** exact probe, shape/dtype/layout, software/backend,
   cache regime, clocks/power/load, raw samples and numerical contract. Another
   card of the same architecture may reuse the method, not the numeric rate.
   Rerun a small canary before trusting a cached rate in a new environment.

Store unknowns and the cheapest way to resolve them. Do not repeatedly try a
known unsupported Windows topology command, privileged profiler counter, or
opaque virtualized topology without a relevant environment/permission change.
This is guidance for saving work, not a mandatory inventory schema or phase gate.

## Calculate a small resource-gap report

```sh
python scripts/kernel_opt.py hardware-profile estimate \
  --model hardware/examples/resource-gap.json
```

The example is synthetic, not a card profile. It yields a conditional 10 us
lower bound, a separate 12.5 us empirical resource reference, and an 11 us
illustrative observation. The remaining speedup ceiling is 1.10x **only under
the supplied bound assumptions**. Observing 9 us instead invalidates the model
comparison, rather than proving a result above physics. Output files, if
requested with `--output`, must be fresh so prior evidence is never replaced.

For each resource, `minimum_work` and `upper_rate_per_second` form a conditional
time lower bound. State their basis explicitly: mandatory work for the permitted
algorithm family, capacity from applicable official evidence, dtype, dense vs
sparse, and clocks. Missing work or capacity produces an unknown, not zero.
Only supply a capacity as an upper rate when that claim is justified: advertised
nominal-clock throughput is not an unconditional bound under boost clocks.

`reference_work` and `measured_rate_per_second` separately estimate resource
service time for a matched implementation. `measurement_basis` should identify
raw samples, environment/device snapshot and reproduction command. The tool
does not fetch or verify those references. Keep traffic units per boundary and
count FLOP consistently (a scalar FMA contributes two FLOP).

Independent resource constraints combine by maximum. Supply any stronger
mandatory serial-path constraint as `dependency_lower_us` with `dependency_basis`;
do not sum mutually overlapping compute/memory time, or assume a maximum proves
an executable schedule. Latency, cache, occupancy, issue, contention and missing
resource constraints can leave substantial unexplained time. The report is
conditional arithmetic, never an automatic certificate, PR decision or proof
that the given implementation is optimal. For deeper conditional-bound research,
see the existing optional performance-limit tools.

The report retains the work/rate inputs and their supplied basis beside each
computed resource term, plus the dependency-path and observed-time basis when
present. This makes the arithmetic explainable after copying the report to a
fresh agent; the original model file remains necessary to check its recorded
SHA256 and any additional context. Assumptions are captured at calculation time,
so a caller's later list edits do not rewrite an already returned report.
Retaining an evidence string does not verify its truth or applicability.

For an optional interleaved deterministic-output comparison,
`paired-compare` retains its existing reproducible output-parity requirement.
Its v2 report binds the actual CSV snapshot, names the complete/incomplete
selected-arm pairs, and counts rows belonging to other arms. Duplicate selected
observations, ambiguous required columns and nonpositive/nonfinite selected
timings are rejected. Missing selected-arm observations keep the available
paired deltas visible but make the decision `INCONCLUSIVE`; they are not silently
dropped to obtain an acceptance. Complete valid inputs retain the previous
median-delta calculation. The interval does not model temporal correlation or
multiple testing. Use an analysis matching the task's numerical contract; do
not fabricate bitwise parity merely to use this optional deterministic helper.

### Worked example with a real SKU

```sh
python scripts/kernel_opt.py hardware-profile estimate \
  --model hardware/examples/rtx5090-cold-copy.json
```

The RTX 5090 example yields a 299.59 µs conditional lower bound from
536,870,912 off-chip bytes and the rated 1.792 TB/s. It requires a cold
source and a destination committed to external memory within the measured
interval. A CUDA event around an ordinary copy does not establish those
conditions. Keep the observed latency empty until a matching experiment.
[NVIDIA reference memory rate](https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/rtx-5090/)

The [B300 dense-FP8 example](examples/b300-dense-fp8-gemm.json) also runs through
`hardware-profile estimate --model hardware/examples/b300-dense-fp8-gemm.json`.
It assumes a full HGX B300 at the applicable rated conditions and classical
4096-square dense dot products. The conservative work count is
`N^2 * (2*N - 1)`, yielding a **30.538 us compute-only conditional lower bound**.
The [vendor datasheet, page 5](https://dam-cdn.nvd.orangelogic.com/AssetLink/1k0p832eq8r5ca0u5383ie5o4tp3bst1.pdf)
lists 9 PFLOPS sparse FP8 per HGX B300 GPU; its footnote gives half that for
dense. The [DGX specification](https://www.nvidia.com/en-us/data-center/dgx-b300/)
lists 72 PFLOPS sparse across eight GPUs. Using 72 instead of 4.5 PFLOPS here
would understate this time floor by 16x.

This model leaves memory traffic and dependency costs unknown, supplies no
observed time, and produces no speedup ceiling. Verify the exact instance,
accumulation path and operating conditions before applying the rate. The
constant-input quick-probe timings are not observations for this generic-input
algorithm model: their data can admit shortcuts, and the shared-device smoke
does not qualify an isolated performance reference. The example's purpose is
to carry scope and units into the next analysis, not claim a measured optimum.

The archived 5090 CUDA Graph probe instead measures separate one-direction
kernels. Recomputing each median from its 25 event samples, then dividing
logical bytes by time, gives these historical rates in decimal TB/s.
[Raw samples](measurements/nvidia/rtx5090_sm120_gpu6/cuda13.3_driver595.45.04/cuda_core_service_v1/raw_results.json)

| Logical work per kernel | Read | Write |
| ---: | ---: | ---: |
| 16 MiB | 3.507 | 2.960 |
| 64 MiB | 3.975 | 3.300 |
| 128 MiB | 1.489 | 1.630 |
| 256 MiB | 1.507 | 1.612 |

Each graph repeatedly operates on the same allocation, with distinct
16 MiB slices within a kernel. The working-set change is consistent with
a different cache regime. Physical traffic remained unobserved because
counter access was denied. Keep these legacy samples out of the numerical
copy model. To compare against its bound, verify the cold source and
destination writeback within the actual timing interval, or state a different
boundary and model its mandatory traffic separately.
[Counter access record](measurements/nvidia/rtx5090_sm120_gpu6/ncu_counter_access.json)

## Keep reusable knowledge, not a machine-status archive

Keep raw profiles, UUIDs, host access details and environment logs local. Publish
sanitized reproducible calibration examples and scoped lessons that change a
future decision. Search `knowledge` before contributing. A response curve needs
its shape/precision/cache/runtime conditions and failures, not just a peak score.

References: [NVIDIA management queries](https://docs.nvidia.com/deploy/nvidia-smi/),
[Nsight Compute resource and Roofline analysis](https://docs.nvidia.com/nsight-compute/ProfilingGuide/).
