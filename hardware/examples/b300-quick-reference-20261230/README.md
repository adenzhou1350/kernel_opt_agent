# B300: a small existing-runtime reference

The existing [Torch probe](../../probes/torch_quick_reference.py) ran once on a
NVIDIA B300 SXM6 AC (SM103, 148 SMs) using Torch 2.11.0+cu130. No installation,
source compilation, model download or service changes were needed. The
[sanitized result](reference.json) retains all 28 CUDA event samples, conditions
and the exact probe source identity; host addresses and device UUID are omitted.

| Operation | Configuration | Median | Derived reference |
| --- | --- | ---: | ---: |
| FP32 copy | 8 MiB source + 8 MiB destination | 12.128 us | 1.383 TB/s logical read+write |
| FP32 copy | 256 MiB source + 256 MiB destination | 88.576 us | 6.061 TB/s logical read+write |
| BF16 GEMM | M=N=K=2048 | 24.320 us | 0.706 PFLOP/s |
| BF16 GEMM | M=N=K=4096 | 84.512 us | 1.626 PFLOP/s |

Rates use decimal units, `2 * buffer_bytes / seconds` for copy and
`2 * M * N * K / seconds` for GEMM. Each case uses three warmups and seven
sequential samples in eager mode, reusing its buffers. BF16 reduced-precision
reductions were disabled. Constant-input checks passed for all four cases;
these are sanity checks, not general numerical qualification.

## Conditions and limits

The selected GPU had three zero-used-memory, zero-utilization and empty visible
compute-process admission samples. The owner held both existing site cooperating
lock paths. Other GPUs were occupied; whole-host exclusivity and complete
container process visibility are not established. The capture enforced a
120-second deadline, sampled 64 GiB device-free/32 GiB host-available reserves,
two-CPU affinity and a 1 GiB Torch allocator cap. Peak allocated tensor memory
was 603,981,824 bytes (576 MiB). The command completed in 20.79 seconds including
admission/import/setup/cleanup; this is not kernel time or an environment speedup.
The selected device returned to zero used MiB with no visible compute processes;
the child group exited and cooperating locks were released.

The SM clock was 135 MHz before and 2032 MHz after the capture, not a per-sample
clock measurement. Early small-copy and GEMM samples drift. This one process
does not establish steady-state rates, confidence intervals or cross-run
reproducibility. Keep the raw sequence rather than selecting its fastest sample.

The observed L2 capacity was 126.5 MiB. A smaller working set does not prove L2
residency; a larger set does not measure HBM transactions. Copy counts logical
bytes, and GEMM describes these shapes and this backend. None of these rates is
a physical upper bound, chip saturation claim, current-vLLM qualification,
whole-model speedup or evidence of a near-optimal kernel.

## Reuse by the next layer

Use this as a cheap initial scale check for a matching operator and runtime.
For a real workload, first check reached shapes, precision, layout, launch mode
and unavoidable work. Recheck a small canary after runtime, power, load or device
changes; measure a matched service curve only if it changes the next decision.
Do not divide arbitrary model FLOPs or bytes by this table and call the result
a theoretical optimum.

The actual private handoff bound all four entries as `empirical_reference` to
the measured GPU UUID and the exact earlier multi-device profile SHA. Both public
`hardware-profile handoff` output formats accepted that binding. NVLink data in
that profile belonged to a different GPU and was correctly left unattached to
this device. A same-SKU observation is not permission to copy UUID-specific
rates or transport observations into another profile. See
[the profiling guide](../../PROFILING.md#calibrate-only-what-can-change-the-next-decision)
for the existing probe command and the explicit `--rates` fields.
