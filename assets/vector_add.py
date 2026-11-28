"""Minimal A6 Triton smoke test; launch through cannsim, compare on CPU."""
import hashlib
import json
import os
import shutil
from pathlib import Path

import torch
import torch_npu
import triton
import triton.language as tl

if os.environ.get("PROBE_NPU_UTILS"):
    from triton.backends.ascend.driver import NPUUtils

    source_so = Path(os.environ["PROBE_NPU_UTILS"]).resolve(strict=True)
    fixed_so = Path(os.environ["TRITON_CACHE_DIR"]) / "fixed-utils/npu_utils.so"
    fixed_so.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_so, fixed_so)
    NPUUtils._build_or_get_cached_so = lambda self: str(fixed_so)
    print(f"NPU_UTILS={fixed_so}", flush=True)


@triton.jit
def add_one(X, Y, N: tl.constexpr, BLOCK: tl.constexpr):
    i = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    x = tl.load(X + i, i < N, other=0)
    tl.store(Y + i, x + 1.0, i < N)


def main():
    n = 256
    cpu_x = torch.arange(n, dtype=torch.float32) / 16
    x = cpu_x.npu()
    y = torch.empty_like(x)
    print("KERNEL_START", flush=True)
    add_one[(1,)](x, y, N=n, BLOCK=256)
    actual = y.cpu()
    expected = cpu_x + 1
    torch.testing.assert_close(actual, expected, rtol=0, atol=0)
    assert torch.isfinite(actual).all().item()
    maps = Path("/proc/self/maps").read_text()
    Path("process-maps.txt").write_text(maps)
    libraries = {}
    for line in maps.splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) == 6 and "camodel" in fields[5]:
            path = Path(fields[5])
            if path.is_file() and str(path) not in libraries:
                libraries[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    result = {
        "operator": "add_one", "shape": [n], "dtype": "float32",
        "grid": [1], "BLOCK": 256, "checks": 1, "elements": n,
        "numeric_pass": True, "max_abs_error": (actual - expected).abs().max().item(),
        "model_libraries": libraries,
    }
    Path("result.json").write_text(json.dumps(result, indent=2))
    print("TRITON_VECTOR_ADD_PASS", flush=True)


if __name__ == "__main__":
    main()
