# B300 two-device copy: shared-device operational smoke

The opt-in peer-copy probe at `095f53d9680de848ccad9383f3fd7e36888ceda9`
completed on two B300 SXM6 devices with Torch2.11.0+cu130. Both UUID mappings
and peer-access directions matched, changing-byte/full-constant-tail checks
passed, and each GPU's peak Torch allocation was536873984 bytes (about512MiB).
The [sanitized observation](smoke.json) retains four cases and32 raw timings.

The256MiB diagnostic medians were0.374097/0.3724045ms, or about718/721GB/s of
one-way payload. These are **not qualified isolated performance references**:
the devices already reported about237/218GiB of used memory. Compute-process
lists were empty despite that occupancy, so they cannot establish process
visibility, quiescence or isolation. The samples also include host/copy/sync
overhead and cache effects. No profiler/counter observation attributes a
physical NVLink/PCIe route; no bidirectional/collective or physical roof follows.
Nothing was written into the handoff's DRAM-bandwidth rates.

The first attempted pair had a cooperating-lock conflict before any native
child started. That attempt remains separate. A fresh unlocked pair used a
documented16GiB residual-memory guard, <1GiB Torch allocator cap per device,
120s outer timeout and both existing lock roots. It completed in12.214s;
sampled headroom stayed above the reserve, the command exited normally, no
process-group cleanup was required, locks released and reported device memory
returned to initial values. The existing process-visibility limitation remains.
The probe does not stop or configure other workloads, clocks, drivers or services.

This qualifies the probe's observed operation on that runtime, not a reusable
idle-device rate, general numerical correctness or a current-vLLM environment.
Reuse the probe on an appropriately allocated pair when a workload actually
needs a transfer reference. Keep exact runtime/device/load conditions with it.
