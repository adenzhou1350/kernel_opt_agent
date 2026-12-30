# Map a reference to a real model before tuning

One B300 diagnostic completed with the public
[Qwen2.5-0.5B FP8 checkpoint](https://huggingface.co/RedHatAI/Qwen2.5-0.5B-FP8-dynamic/tree/012e145ce40f02fa8f30f9cfa190238ff12e64aa).
Seven model/tokenizer files were checked against that immutable revision,
including the full weight SHA256. Runtime: vLLM
`0.36.0rc1.dev968+g7e8f855cd`, Torch `2.14.0+cu132`, transformers `5.25.1`,
compressed-tensors `0.20.1`. This is a retained runtime, not a full current-main
qualification. [checks.json](checks.json) records the sanitized observations.

The supported configuration explicitly selects **Triton attention** and keeps
the FP8 linear backend **auto**, TP1, BF16 model dtype, eager execution and the
in-process engine. It uses a 512-token context limit, four sequences, a 256-token
scheduler budget and a 64 MiB KV allocation. These are diagnostic choices,
not default-serving performance evidence.

The loaded model is `TransformersForCausalLM`. Its actual implementation fuses
Q/K/V and gate/up, leaving 96 FP8 linears across 24 layers; the embedding and
LM head remain BF16. All 96 select `CutlassFp8LinearKernel` naturally. Four
fixed prompts contain 5/12/57/113 tokens. After one same-input warmup, a profile
records another greedy eight-token generation per prompt, with EOS ignored.

The measured forward calls have these **M, N, K** values:

| Linear | Prefill | Decode | Calls, prefill / decode |
| --- | --- | --- | ---: |
| QKV | 187, 1152, 896 | 4, 1152, 896 | 24 / 168 |
| Attention output | 187, 896, 896 | 4, 896, 896 | 24 / 168 |
| Gate/up | 187, 9728, 896 | 4, 9728, 896 | 24 / 168 |
| Down | 187, 896, 4864 | 4, 896, 4864 | 24 / 168 |

Both A and B are FP8 E4M3; A is row-major and B column-major. Activation scales
are FP32 `[M,1]`, weight scales FP32 `[N,1]`, and output is BF16. Tensor metadata
from the forwarding wrappers agrees with all 768 CPU operator input shapes.
Each `_C::cutlass_scaled_mm` has a correlated CUDA launch/kernel; 768 separate
per-token quantization calls also have CUDA activity. Thus quantization belongs
in a matched model-path cost analysis, even though the generic GEMM reference
converts its inputs outside timing.
Compilation/fusion and graphs can change this inventory; this eager trace does
not show that production is missing those optimizations.

The profiler contains 768 CPU user ranges **and** 768 mirrored GPU user ranges
with the same names. They are different event categories, not 1,536 GEMM calls.
Count `cpu_op`, launch correlations and `kernel` activities separately; neither
the label text nor a mirrored range independently establishes a kernel count.

The successful capture exited normally in 49.53s, with about 712 MiB peak Torch
allocation. That wall includes startup/profiling and is not GPU-active time,
isolated throughput or total pipeline cost. It used three admission samples,
an 8 GiB Torch cap, a 480s wall bound, sampled 16 GiB device/32 GiB host reserves
and cooperating locks. Existing device allocation was unchanged before/after;
no forced process-group cleanup was needed. Source hashes remained unchanged.

Two earlier attempts remain failures: default FlashInfer attention could not
find its fixed FMHA artifact with automatic downloads disabled; a subsequent
attempt initialized successfully but the owner observer read the wrong object
(`quant_method.scheme` instead of `layer.scheme`). The corrected observer was
checked on CPU before the successful attempt. No production source was patched.
The Triton diagnostic does **not** repair or certify default FlashInfer attention.

For another authorized model investigation, reuse a compatible existing runtime,
pin and verify the checkpoint, collect the naturally selected linears and exact
inputs, then profile one representative generation with the site's resource
guards. Retain the CPU/launch/kernel joins and the actual attention/graph mode.
The optional native execution tooling can capture the worker; no new runner or
service is necessary. Raw weights, private workers, host identities and traces
remain outside Git. The file records their relevant source/trace identities.

This case and the [seeded square reference](../b300-seeded-reference-20261231/README.md)
have different software, shapes, scale granularity and CUDA implementations.
Do not transfer its rates, numerical checks or peak-FLOP gap to these calls.
Four short generations do not qualify model accuracy, a speedup or an optimum.
Use the reached geometry and conversion/dependency costs to choose the next
matched experiment before implementing an optimization.
