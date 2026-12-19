"""Verify Triton receipt consistency, not source semantics. Never launch a case."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys


def require(ok, field):
    if not ok:
        raise ValueError(field)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'duplicate key')
    return obj


def bound(record, *, allow_empty=False):
    path = Path(record['path'])
    require(str(path.resolve()) == record['path'] and path.is_file(),
            f'missing or noncanonical file: {path}')
    require(allow_empty or path.stat().st_size, f'empty file: {path}')
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    require(digest.hexdigest() == record['sha256'], f'digest mismatch: {path}')
    return path


def decision(item, name, target):
    state = item['applicability']
    require(text(item['criteria']) and text(item['reason']), name + ' criteria/reason')
    require(state in ('适用', '不适用', '未确认'), name + ' applicability')
    if name == 'context':
        require(state != '未确认', 'unknown context implementation')
    else:
        calls = item['calls']
        require(isinstance(calls, list) and all(map(text, calls)) and item['backward'] is bool(calls),
                'backward/calls')
        require(calls or state == '不适用', 'forward only')
    needed = item['needed']
    require(type(needed) is bool and item['applied'] is needed, name + ' needed/applied')
    if needed:
        require(state == '适用', name + ' not confirmed')
        bound(item['before'])
        bound(item['diff'])
        require(item['before']['sha256'] != target['sha256'], name + ' unchanged')


def verify(args):
    run = args.run.resolve(strict=True)
    raw = (run / 'triton-compat.json').read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    pin = run / 'triton-compat.sha256'
    if args.stage != 'pre':
        require(pin.read_text().strip() == digest, 'changed pre receipt')
    pre = json.loads(raw, object_pairs_hook=unique)
    src = pre['source']
    require(src['run'] == str(run) and src['execution'] == args.mode and text(src['versions']),
            'run/execution/versions')
    files = src['files']
    required = {'case', 'python', 'builder', 'driver', 'utils'}
    require(required <= files.keys(), 'source files')
    tools = set()
    if args.stage != 'post':
        tools = {key for key in files if key.startswith('tool:')}
        require(bool(tools) == ('tool_versions' in files), 'tools/tool_versions must be paired')
        if tools:
            required.update(tools, {'tool_versions'})
    for key, record in files.items():
        path = bound(record, allow_empty=key not in required)
        if key in tools:
            require(text(key[5:]), 'empty tool name')
            require(os.access(path, os.X_OK), f'not executable: {path}')
    decision(pre['context'], 'context', files['utils'])
    decision(pre['autograd'], 'autograd', files['case'])
    capture = pre['capture']
    maps = Path(capture['maps'])
    require(text(capture['method']) and maps.resolve().is_relative_to(run) and maps != run
            and str(maps.resolve()) == capture['maps'], 'capture')
    if args.stage != 'post':
        require(src['cwd'] == str(Path.cwd()) and args.command and text(args.command[0])
                and src['command'] == args.command, 'cwd/command')
        require(args.cache and args.cache.resolve().is_relative_to(run)
                and str(args.cache.resolve()) == src['cache'] and args.cache.resolve() != run,
                'cache')
        if args.stage == 'pre':
            with pin.open('x') as stream:
                print(digest, file=stream)
        return

    result = json.loads((run / 'triton-compat-result.json').read_bytes(), object_pairs_hook=unique)
    require(result['pre_sha256'] == digest, 'pre_sha256')
    require(result['status'] == 'passed' and result['natural_exit'] is True, 'status/natural_exit')
    for key, filename in [('app_exit', 'app-exitcode'), ('executor_exit', 'exitcode')]:
        if args.mode == 'CAModel':
            filename = 'app-exitcode'
        require(type(result[key]) is int and result[key] == 0 and (run / filename).read_text().strip() == '0', key)
    evidence = result['evidence']
    require({'maps', 'symbols', 'result', 'model', 'extension', 'build'} <= evidence.keys(), 'evidence')
    paths = {key: bound(record) for key, record in evidence.items()}
    require(paths['maps'] == maps, 'capture mismatch')
    for key in ('symbols', 'result', 'build'):
        require(paths[key].is_relative_to(run), key + ' outside run')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('pre', 'check', 'post'))
    parser.add_argument('run', type=Path)
    parser.add_argument('mode', choices=('npusim', 'CAModel'))
    parser.add_argument('cache', nargs='?', type=Path)
    # Only the protocol separator belongs to us; argparse must not see user argv.
    argv = sys.argv[1:]
    split = argv.index('--') if '--' in argv else len(argv)
    args = parser.parse_args(argv[:split])
    args.command = argv[split + 1:]
    try:
        verify(args)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as error:
        print(f'Triton receipt rejected: {error}', file=sys.stderr)
        sys.exit(2)
