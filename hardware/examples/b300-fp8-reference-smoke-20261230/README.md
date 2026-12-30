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
