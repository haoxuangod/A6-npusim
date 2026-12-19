"""One-shot fallback admission check, never a launcher/lock/monitor.

CPU capacity is a hard limit; current CPU load needs an explicit user choice.
Memory reserve is conservative project policy, not a performance guarantee.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time


DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / 'config' / 'resources.json'


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate resource policy key')
    return result


def validate_policy(policy):
    def keys(obj, expected):
        if not isinstance(obj, dict) or obj.keys() != expected:
            raise ValueError(f'expected resource policy keys: {sorted(expected)}')

    keys(policy, {'memory', 'cpu'})
    memory = policy['memory']
    keys(memory, {'reserve_percent', 'reserve_gib'})
    keys(policy['cpu'], {'warn_usage_percent'})
    if all(value is None for value in memory.values()):
        raise ValueError('at least one memory reserve required')
    for key, value in {**memory, **policy['cpu']}.items():
        if key in memory and value is None:
            continue
        if (type(value) not in (int, float) or value <= 0
                or (type(value) is float and not math.isfinite(value))
                or (key.endswith('_percent') and value > 100)):
            raise ValueError(f'invalid resource policy: {key}')
    return policy


def policy_float(token):
    # Downstream JSON and reserve_bytes both use the shortest float spelling.
    value = float(token)
    try:
        if math.isfinite(value) and Decimal(token) == Decimal(str(value)):
            return value
    except InvalidOperation:
        pass
    raise ValueError('resource policy number cannot round-trip')


def load_policy(path=DEFAULT_CONFIG):
    with Path(path).open(encoding='utf-8') as stream:
        return validate_policy(json.load(stream, object_pairs_hook=unique_keys, parse_float=policy_float))


def reserve_bytes(total, memory):
    # Round up only after scaling; a fraction of a byte is not free capacity.
    percent = Fraction(str(memory['reserve_percent'] or 0))
    gib = Fraction(str(memory['reserve_gib'] or 0))
    return math.ceil(max(total * percent / 100, gib * (1 << 30)))


def cpu_percent(before, after):
    # /proc/stat: guest is already included in user/nice; use first 8 counters.
    def counters(text):
        fields = text.partition('\n')[0].split()
        if len(fields) < 9 or fields[0] != 'cpu':
            raise ValueError('missing aggregate CPU counters')
        return [int(value) for value in fields[1:9]]
    old, new = counters(before), counters(after)
    delta = [b - a for a, b in zip(old, new)]
    if any(value < 0 for value in delta) or sum(delta) <= 0:
        raise ValueError('invalid CPU counter interval')
    # Count iowait as pressure, not spare CPU, for this conservative gate.
    return 100 * (sum(delta) - delta[3]) / sum(delta)


def memory(text):
    values = {}
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0] in ('MemTotal:', 'MemAvailable:'):
            if len(parts) != 3 or parts[2] != 'kB':
                raise ValueError('unsupported memory units')
            values[parts[0]] = int(parts[1]) * 1024
    if not {'MemTotal:', 'MemAvailable:'} <= values.keys():
        raise ValueError('MemAvailable and MemTotal required')
    return values['MemTotal:'], values['MemAvailable:']


def sample_linux(read_cpu=None, read_memory=None, sleep=time.sleep):
    read_cpu = read_cpu or (lambda: Path('/proc/stat').read_text())
    read_memory = read_memory or (lambda: Path('/proc/meminfo').read_text())
    previous = read_cpu()
    samples = []
    for _ in range(3):
        sleep(1)
        current = read_cpu()
        total, available = memory(read_memory())
        samples.append(dict(cpu_percent=cpu_percent(previous, current),
                            total_bytes=total, available_bytes=available))
        previous = current
    return samples


# Microsoft WMI raw CPU inverse timer formula; no localized counter paths.
# https://learn.microsoft.com/en-us/windows/win32/wmisdk/wmi-tasks--performance-monitoring
WINDOWS_SAMPLE = r'''
$ErrorActionPreference = 'Stop'
function Cpu { Get-CimInstance Win32_PerfRawData_PerfOS_Processor -Filter "Name='_Total'" }
$p = Cpu
$cpus = [int](Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
$rows = @(for ($i = 0; $i -lt 3; $i++) {
    Start-Sleep -Seconds 1
    $c = Cpu
    $dt = [double]$c.Timestamp_Sys100NS - [double]$p.Timestamp_Sys100NS
    if ($dt -le 0) { throw 'Invalid host CPU interval' }
    $idle = [double]$c.PercentProcessorTime - [double]$p.PercentProcessorTime
    $m = Get-CimInstance Win32_OperatingSystem
    if ($null -eq $m.FreePhysicalMemory -or $null -eq $m.TotalVisibleMemorySize) {
        throw 'Missing host memory data'
    }
    [pscustomobject]@{
        cpu_percent = 100 * (1 - $idle / $dt)
        total_bytes = [long]$m.TotalVisibleMemorySize * 1024
        available_bytes = [long]$m.FreePhysicalMemory * 1024
        logical_cpus = $cpus
    }
    $p = $c
})
ConvertTo-Json -InputObject $rows -Compress
'''


def sample_windows():
    encoded = base64.b64encode(WINDOWS_SAMPLE.encode('utf-16-le')).decode('ascii')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                             '-EncodedCommand', encoded], capture_output=True,
                            timeout=30, check=False)
    if result.returncode:
        raise ValueError(f'Windows host sampling failed (exit {result.returncode}): {result.stderr!r}')
    # PowerShell progress stderr can use a different encoding; only stdout is data.
    return json.loads(result.stdout.decode('utf-8-sig'))


def evaluate(guest, host, wsl, task_memory_bytes, probe, threads, effective_cpus,
             cpu_load_choice=None, *, policy=None):
    policy = load_policy() if policy is None else validate_policy(policy)
    reasons, cpu_warnings = [], []
    capacities, idle_cpus = [], []
    valid_data = True
    if cpu_load_choice not in (None, 'recommended', 'original'):
        reasons.append('invalid CPU load choice')
    valid_threads = type(threads) is int and threads > 0
    if not valid_threads:
        reasons.append('positive final thread budget required')
    if (task_memory_bytes is not None and
            (type(task_memory_bytes) is not int or task_memory_bytes <= 0)):
        reasons.append('invalid task memory budget')
    elif task_memory_bytes is None and not probe:
        reasons.append('unknown task memory: only an explicit first small serial probe is allowed')
    for label, samples in [('guest', guest)] + ([('host', host)] if wsl else []):
        if not isinstance(samples, list) or len(samples) != 3:
            reasons.append(label + ': three current samples required')
            valid_data = False
            continue
        sample_capacities, memory_totals = set(), set()
        for index, sample in enumerate(samples):
            if not isinstance(sample, dict):
                reasons.append(label + ': invalid sample')
                valid_data = False
                continue
            cpu, total, available = (sample.get(key) for key in
                                     ('cpu_percent', 'total_bytes', 'available_bytes'))
            if (type(cpu) not in (float, int) or not math.isfinite(cpu) or not 0 <= cpu <= 100
                    or type(total) is not int or total <= 0
                    or type(available) is not int or not 0 <= available <= total):
                reasons.append(f'{label}[{index}]: invalid CPU/memory data')
                valid_data = False
                continue
            memory_totals.add(total)
            if cpu >= policy['cpu']['warn_usage_percent']:
                cpu_warnings.append(f'{label}[{index}]: CPU pressure {cpu}%')
            cpus = effective_cpus if label == 'guest' else sample.get('logical_cpus')
            if type(cpus) is not int or cpus < 1:
                reasons.append(f'{label}[{index}]: effective CPU capacity required')
                valid_data = False
            else:
                sample_capacities.add(cpus)
                capacities.append(cpus)
                idle = cpus * ((100 - cpu) / 100)
                idle_cpus.append(idle)
                if valid_threads and threads > idle:
                    cpu_warnings.append(f'{label}[{index}]: final threads exceed currently idle CPU capacity')
            budget = task_memory_bytes if type(task_memory_bytes) is int and task_memory_bytes >= 0 else 0
            if available - budget < reserve_bytes(total, policy['memory']):
                reasons.append(f'{label}[{index}]: insufficient memory reserve after task budget')
        if len(sample_capacities) > 1 or len(memory_totals) > 1:
            reasons.append(label + ': inconsistent CPU/memory capacity across samples')
            valid_data = False
    cpu_capacity = min(capacities) if valid_data else None
    recommended_threads = None
    if cpu_capacity is not None and valid_threads:
        if threads > cpu_capacity:
            reasons.append('final threads exceed verified CPU capacity')
        minimum_idle = min(idle_cpus)
        recommended_threads = max(1, min(threads, cpu_capacity, math.floor(minimum_idle)))
        if minimum_idle < 1:
            cpu_warnings.append('one thread is only the minimum legal suggestion; '
                                'does not guarantee idle CPU or performance')
    status = ('rejected' if reasons else
              'needs_cpu_choice' if cpu_warnings and cpu_load_choice is None else 'allowed')
    return dict(allowed=status == 'allowed', status=status, reasons=reasons, policy=policy,
                cpu_warnings=cpu_warnings, recommended_threads=recommended_threads,
                cpu_capacity=cpu_capacity, cpu_load_choice=cpu_load_choice,
                final_threads=threads, effective_cpus=effective_cpus,
                task_memory_bytes=task_memory_bytes, probe=probe,
                max_new_tasks=1, memory_guaranteed=False)


def check_scope():
    """Do not mistake whole-machine samples for a restricted container's budget."""
    if len(os.sched_getaffinity(0)) != os.cpu_count():
        raise ValueError('restricted CPU affinity: use existing service scope-aware admission')
    lines = Path('/proc/self/cgroup').read_text().splitlines()
    if not lines:
        raise ValueError('missing cgroup scope data')
    if any(not line.startswith('0::') for line in lines):
        raise ValueError('cgroup v1/hybrid scope unsupported: use service admission')
    for line in lines:
        relative = Path(line.split('::', 1)[1].lstrip('/'))
        if '..' in relative.parts:
            raise ValueError('unresolved cgroup namespace')
        root = Path('/sys/fs/cgroup')
        current = root / relative
        if not current.is_dir():
            raise ValueError('cannot resolve current cgroup')
        while True:
            for filename in ('cpu.max', 'memory.max', 'memory.high'):
                path = current / filename
                if path.exists() and path.read_text().split()[0] != 'max':
                    raise ValueError('restricted cgroup: use service scope-aware admission')
            if current == root:
                break
            current = current.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='new receipt path')
    parser.add_argument('--task-memory-bytes', type=int)
    parser.add_argument('--threads', type=int, required=True, help='final configuration thread budget')
    parser.add_argument('--effective-cpus', type=int, required=True, help='verified launch CPU capacity')
    parser.add_argument('--probe', action='store_true', help='first small serial probe only')
    parser.add_argument('--cpu-load-choice', choices=('recommended', 'original'),
                        help='actual user choice for this attempt; never bypasses hard limits')
    parser.add_argument('--wsl', action='store_true', help='require Windows host sampling even if autodetection misses')
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG, help='resource policy JSON')
    args = parser.parse_args()
    receipt = dict(allowed=False, status='rejected', reasons=[], policy=None, policy_path=str(args.config),
                   samples=3, interval_seconds=1,
                   cpu_warnings=[], recommended_threads=None, cpu_capacity=None,
                   cpu_load_choice=args.cpu_load_choice,
                   max_new_tasks=1, memory_guaranteed=False,
                   final_threads=args.threads, effective_cpus=args.effective_cpus,
                   task_memory_bytes=args.task_memory_bytes, probe=args.probe,
                   started_at=datetime.now(timezone.utc).isoformat(), guest=None, host=None)
    try:
        receipt['policy'] = load_policy(args.config)
        if not sys.platform.startswith('linux'):
            raise ValueError('run this gate in the actual Linux/WSL launch environment')
        release = Path('/proc/sys/kernel/osrelease').read_text().lower()
        wsl = args.wsl or 'microsoft' in release or bool(os.environ.get('WSL_INTEROP'))
        receipt['wsl'] = wsl
        check_scope()
        if args.effective_cpus != len(os.sched_getaffinity(0)):
            raise ValueError('CPU capacity changed or restricted: re-adapt configuration')
        # Host and guest windows overlap; never read a cached host snapshot.
        with ThreadPoolExecutor(max_workers=2) as pool:
            guest = pool.submit(sample_linux)
            host = pool.submit(sample_windows) if wsl else None
            receipt['guest'] = guest.result()
            receipt['host'] = host.result() if host is not None else None
        receipt.update(evaluate(receipt['guest'], receipt['host'], wsl,
                                args.task_memory_bytes, args.probe, args.threads,
                                args.effective_cpus, cpu_load_choice=args.cpu_load_choice,
                                policy=receipt['policy']))
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        receipt['allowed'] = False
        receipt['reasons'].append(str(error))
    receipt['finished_at'] = datetime.now(timezone.utc).isoformat()
    # No overwrite: old successful receipts must not be reused after a failed attempt.
    try:
        with args.output.open('x', encoding='utf-8') as stream:
            json.dump(receipt, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(receipt, ensure_ascii=False, allow_nan=False))
    if receipt['status'] == 'needs_cpu_choice':
        print(f"本次 CPU 负载偏高：接受本次推荐 {receipt['recommended_threads']} 线程，"
              f"还是保持原 {receipt['final_threads']} 线程？等待用户答复，尚未启动。", file=sys.stderr)
        return 3
    return 0 if receipt['allowed'] else 2


if __name__ == '__main__':
    sys.exit(main())
