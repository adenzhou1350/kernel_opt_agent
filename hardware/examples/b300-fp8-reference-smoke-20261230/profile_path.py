import hashlib
import importlib.util
import json
from pathlib import Path
import resource
import sys

resource.setrlimit(resource.RLIMIT_CPU, (90, 90))
resource.setrlimit(resource.RLIMIT_FSIZE, (8 * 1024**2, 8 * 1024**2))
import torch  # noqa: E402 -- apply process limits before loading Torch

torch.set_num_threads(1)
device, source, destination = sys.argv[1:]
destination = Path(destination)
assert torch.cuda.device_count() == 1
props = torch.cuda.get_device_properties(0)
assert str(props.uuid).lower().removeprefix("gpu-") == device.lower().removeprefix(
    "gpu-"
)
torch.cuda.set_per_process_memory_fraction(1024**3 / props.total_memory, 0)
assert torch.autograd.kineto_available()
assert torch.profiler.ProfilerActivity.CUDA in torch.profiler.supported_activities()
spec = importlib.util.spec_from_file_location("scoped_reference", source)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
with torch.profiler.profile(
    activities=[
        torch.profiler.ProfilerActivity.CPU,
        torch.profiler.ProfilerActivity.CUDA,
    ],
    record_shapes=True,
    profile_memory=False,
    with_stack=False,
) as profiler:
    result = probe.run_probe(torch, device, "float8_e4m3fn")
trace = destination.with_name("trace.json")
assert not trace.exists()
profiler.export_chrome_trace(str(trace))
raw = trace.read_bytes()
events = json.loads(raw)["traceEvents"]
kernels = [e for e in events if e.get("cat") == "kernel"]
assert kernels, (
    "No CUDA kernel events; preserve the trace and do not infer GPU activity from CPU operator records."
)
result.update(
    observation_scope="Profiled API path only; profiler timings are not qualified performance measurements.",
    profiler={"record_shapes": True, "with_stack": False, "profile_memory": False},
    trace={
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "kernel_event_count": len(kernels),
        "kernel_names": sorted({e["name"] for e in kernels}),
        "scaled_mm_cpu_events": len(
            [
                e
                for e in events
                if "_scaled_mm" in e.get("name", "") and e.get("cat") == "cpu_op"
            ]
        ),
    },
)
with destination.open("x") as stream:
    json.dump(result, stream, indent=2, allow_nan=False)
print(
    json.dumps(
        {
            "state": "PROFILE_CAPTURED_WITH_CUDA_KERNEL_EVENTS",
            "trace": result["trace"],
            "peak_allocated_bytes": result["peak_allocated_bytes"],
        }
    ),
    flush=True,
)
