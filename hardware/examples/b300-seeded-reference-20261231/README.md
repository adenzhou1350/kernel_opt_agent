# B300 seeded signed-input checks

The optional `--input-pattern rademacher` mode in
[`torch_quick_reference.py`](../../probes/torch_quick_reference.py) passed on an
existing B300 / Torch 2.11.0+cu130 / Python 3.12.13 runtime. No installation,
native build, clock change or model download was needed.

Each shape starts a private CUDA generator at seed 20261231. It draws signs for
A in {-1/8,+1/8} and B in {-1/4,+1/4}. After the repetitions, the complete final
output tensor is compared exactly with an independent FP32 GEMM converted to
BF16, with TF32 disabled by policy. Individual timing repetitions are not checked.
For these 2048/4096 reductions the products and partial sums are exactly
representable in FP32; final BF16 rounding remains part of the comparison.
This is a fixed, limited input distribution, not general numerical validation.

Two separate profiler captures passed:

| Input mode | Shapes | Full-output checks | Correlated GEMM calls |
| --- | --- | --- | ---: |
| FP8 E4M3, BF16 output, scalar scales=1, non-fast accumulation | 2048/4096 square | exact match | 20 |
| BF16, full-precision reduction policy | 2048/4096 square | exact match | 20 |

The traces also contain two FP32 reference `aten::mm` calls per capture. The
FP8 calls used `nvjet_sm103_qqtst_128x256_128x6_2x2_2cta_h_bz_TNT`; BF16 used
`nvjet_sm103_tst_128x256_64x6_2x2_2cta_h_bz_NNT`. CPU operation, CUDA launch and
kernel were checked by external ID/correlation for every timed/warmup call.
Kernel names do not attest SASS or the precise accumulation implementation.

[checks.json](checks.json) retains sanitized runtime/source/trace identities,
raw event samples and clock/load snapshots. All non-`main` AST nodes in the
published probe equal the captured bytes; the sole later change adds CLI help
text/formatting. The private worker additionally exercised and checked restoration
of initially enabled TF32 and reduced-precision flags. The normal probe restores
the caller's policies on success and failure; focused unit tests cover a device
query failure before tensor allocations.

Both captures used a fresh sampled guard, two cooperating locks, a 120s deadline,
16 GiB device/32 GiB host reserves and a 1 GiB Torch allocator cap. Peak Torch
allocation was 576 MiB in each. Capture walls were 28.81s and 47.43s; these are
not GPU seconds. BF16 ran on a shared GPU with 243,044 MiB already in use;
that level returned unchanged after the child exited. Sampled guards passed,
no forced child cleanup was needed and locks released. Two earlier BF16 attempts
were rejected for device activity before any probe child started.

For authorized reproduction, first coordinate a device and check headroom:

```sh
CUDA_VISIBLE_DEVICES=GPU-<full-uuid> timeout 120 /existing/python \
  hardware/probes/torch_quick_reference.py --device GPU-<full-uuid> \
  --matmul-dtype float8_e4m3fn --input-pattern rademacher \
  --output /fresh/task-private/seeded.json
```

Omit `--matmul-dtype` for BF16. The CLI repeats the numerical operation/checks,
not the private profiler/resource wrapper; its caller still owns those protections.
FP8 uses column-major B while BF16 retains row-major B. Different devices, layouts,
clocks, cache state and profiler overhead preclude a cross-precision speedup or
isolated rate claim from this pair. Neither capture establishes a physical roof,
model reachability, generic quantization accuracy or a near-optimal operator.
The compute-only [conditional bound example](../b300-dense-fp8-gemm.json) remains
unpaired with these diagnostic timings and keeps memory/dependency costs unknown.
