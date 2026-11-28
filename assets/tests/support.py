"""Host-side setup and evidence for the two CV examples; no kernel rewrites."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import traceback

import torch


def prepare_runtime():
    import torch_npu  # noqa: F401
    from triton.backends.ascend.driver import NPUUtils

    if not os.environ.get('PROBE_NPU_UTILS'):
        print('NPU_UTILS=native', flush=True)
        return
    source = Path(os.environ['PROBE_NPU_UTILS']).resolve(strict=True)
    target = Path(os.environ['TRITON_CACHE_DIR']) / 'fixed-utils/npu_utils.so'
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    NPUUtils._build_or_get_cached_so = lambda self: str(target)
    print(f'NPU_UTILS={target}', flush=True)


def compare(name, actual, expected, checks, tensors, *, atol, rtol, dk_exception=False):
    actual = actual.detach().cpu().contiguous()
    expected = expected.detach().cpu().contiguous()
    assert actual.shape == expected.shape, (name, actual.shape, expected.shape)
    assert actual.numel() > 0, f'{name}: empty comparison'
    a, b = actual.float(), expected.float()
    close = torch.isclose(a, b, atol=atol, rtol=rtol, equal_nan=False)
    finite = bool(torch.isfinite(a).all() and torch.isfinite(b).all())
    bad_count = int((~close).sum())
    exception_used = False
    if dk_exception and finite and bad_count == 1:
        assert actual.dtype == expected.dtype == torch.bfloat16
        def ordered_bits(x):
            bits = x.view(torch.int16).to(torch.int32) & 0xffff
            return torch.where((bits & 0x8000) != 0, (~bits) & 0xffff, bits | 0x8000)
        distance = (ordered_bits(actual) - ordered_bits(expected)).abs()
        exception_used = bool((distance[~close] <= 2).all())
    metric = dict(name=name, shape=list(actual.shape), dtype=str(actual.dtype),
                  elements=actual.numel(), atol=atol, rtol=rtol,
                  mismatch_count=bad_count, max_abs_error=float((a-b).abs().max()),
                  all_finite=finite, original_dk_exception_used=exception_used,
                  passed=finite and (bad_count == 0 or exception_used))
    checks.append(metric)
    tensors[name] = {'actual': actual, 'expected': expected}
    Path('checks.json').write_text(json.dumps(checks, indent=2))
    print('CHECK ' + json.dumps(metric), flush=True)


def execute(name, config, body):
    start = time.monotonic()
    checks, tensors = [], {}
    error = None
    try:
        prepare_runtime()
        body(checks, tensors)
    except Exception:
        error = traceback.format_exc()
        print(error, flush=True)
    passed = error is None and bool(checks) and all(c['passed'] for c in checks)
    maps = Path('/proc/self/maps').read_text()
    Path('process-maps.txt').write_text(maps)
    libraries, unavailable = {}, []
    for line in maps.splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) != 6 or 'camodel' not in fields[5]:
            continue
        file = Path(fields[5])
        if str(file) in libraries or str(file) in unavailable:
            continue
        try:
            libraries[str(file)] = hashlib.sha256(file.read_bytes()).hexdigest()
        except OSError:
            unavailable.append(str(file))
    kernels = []
    cache = os.environ.get('TRITON_CACHE_DIR')
    if cache:
        for file in Path(cache).glob('*/*.json'):
            data = json.loads(file.read_text())
            if 'target' in data and 'name' in data:
                kernels.append({k: data.get(k) for k in ('name', 'target', 'mix_mode', 'parallel_mode')})
    result = dict(operator=name, config=config, numeric_pass=passed, checks=checks,
                  elements=sum(c['elements'] for c in checks),
                  max_abs_error=max((c['max_abs_error'] for c in checks), default=None),
                  seconds=time.monotonic()-start, model_libraries=libraries,
                  unverifiable_model_paths=unavailable, compiled_kernels=kernels, error=error)
    Path('result.json').write_text(json.dumps(result, indent=2))
    if tensors:
        torch.save(tensors, 'comparison.pt')
    if not passed:
        raise RuntimeError(f'{name} failed; see result.json and checks.json')
    print(f'CASE_NUMERIC_PASS {name}', flush=True)
