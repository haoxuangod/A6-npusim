"""Read a single frozen attempt. No imports from the SDK or user application."""
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path

from preserve_logs import manifest

ROUTES = ('CAModel', 'npusim', 'sim')
GOALS = ('numeric', 'execution', 'performance')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False, indent=2)


def parse(data):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items), '重复 JSON 键')
        return obj
    value = json.loads(data, object_pairs_hook=unique)
    canonical(value)  # also rejects NaN, Infinity and overflow
    return value


def number(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


class Evidence:
    def __init__(self, root):
        require(root.is_dir() and not root.is_symlink(), '需要真实运行目录')
        self.root = root.resolve()
        self.files = {}

    def read(self, name, binary=False):
        path = self.root / name
        require(path.resolve() == path and self.root in path.parents, '证据路径越界或为链接')
        if not path.exists():
            return None
        require(path.is_file(), name)
        digest = hashlib.sha256()
        with path.open('rb') as f:
            if binary:
                for chunk in iter(lambda: f.read(1048576), b''):
                    digest.update(chunk)
            else:
                data = f.read()
                digest.update(data)
        self.files[name] = digest.hexdigest()
        if not binary:
            return data.decode('utf-8').strip()
        return self.files[name]

    def obj(self, name):
        text = self.read(name)
        if text is None:
            return {}
        obj = parse(text)
        require(type(obj) is dict and obj, name)
        require(obj.get('run_id', self.root.name) == self.root.name, name + ' 跨轮')
        return obj


def comparisons(e, raw, folder):
    checks = raw.get('checks', [])
    flag = raw.get('numeric_pass')
    error = raw.get('error')
    require(error is None or (type(error) is str and error.strip()), 'error')
    require(flag is None or type(flag) is bool, 'numeric_pass')
    if type(checks) is int and raw.get('operator') == 'add_one':
        require(checks == 1 and raw['elements'] == 256 and raw['shape'] == [256]
                and raw['dtype'] == 'float32' and number(raw['max_abs_error'])
                and raw['max_abs_error'] == 0 and flag is True, 'vector_add')
        checks = [dict(name='add_one', shape=[256], elements=256, dtype='float32',
                       max_abs_error=0.0, atol=0, rtol=0, passed=True)]
    require(type(checks) is list, 'checks')
    other = e.read(str(folder / 'checks.json'))
    if other is not None:
        saved = parse(other)
        require(type(saved) is list, 'checks.json')
        if raw:
            require(canonical(saved) == canonical(checks), 'checks.json 冲突')
        elif any(item.get('passed') is False for item in saved):
            return dict(status='FAILED', outputs=[], elements=None, max_abs_error=None)
    names = set()
    for c in checks:
        name = c['name']
        require(type(name) is str and name.strip() and name not in names, '输出名称')
        names.add(name)
        require(type(c['passed']) is bool and type(c['elements']) is int and c['elements'] > 0
                and type(c['shape']) is list and all(type(n) is int and n > 0 for n in c['shape'])
                and math.prod(c['shape']) == c['elements'] and type(c['dtype']) is str and c['dtype']
                and all(number(c[k]) for k in ('max_abs_error', 'atol', 'rtol')), name)
        if c['passed']:
            require(c.get('all_finite', True) is True and
                    (c['rtol'] or c['max_abs_error'] <= c['atol']), '比较结论与原误差矛盾')
        if raw.get('operator') in ('fa', 'gemm'):
            tol = 0.005 if raw['operator'] == 'fa' else 0.001
            require(c['atol'] == c['rtol'] == tol and 'mismatch_count' in c, '原比较合同缺失')
        if 'mismatch_count' in c:
            bad, finite = c['mismatch_count'], c['all_finite']
            exception = c.get('original_dk_exception_used', False)
            require(type(bad) is int and 0 <= bad <= c['elements'] and type(finite) is bool
                    and type(exception) is bool and (not exception or
                    (name == 'dk' and bad == 1 and c['dtype'] == 'torch.bfloat16'))
                    and c['passed'] == (finite and (bad == 0 or exception)), name)
    total = sum(c['elements'] for c in checks)
    worst = max((c['max_abs_error'] for c in checks), default=None)
    require(type(raw.get('elements', total)) is int and raw.get('elements', total) == total
            and raw.get('max_abs_error', worst) == worst, '数值汇总冲突')
    expected = {'fa': {'res', 'dq', 'dk', 'dv'}, 'gemm': {'c'}}.get(raw.get('operator'))
    if not checks:
        status = 'NOT_RUN' if error else 'MISSING'
    elif any(not c['passed'] for c in checks):
        status = 'FAILED'
    elif flag is True and not error and (expected is None or names == expected):
        status = 'PASSED'
    else:
        status = 'INCOMPLETE'
    return dict(status=status, outputs=checks, elements=total if checks else None,
                max_abs_error=worst)


def final_gate(e, launch):
    paths = list(e.root.glob('resources-*.json'))
    if (e.root / 'resources.json').exists():
        paths.append(e.root / 'resources.json')
    gates = {p.name: e.obj(p.name) for p in paths}
    ref = None
    if 'resource_receipt' in launch:
        # The original absolute path is an identity, never a file to open.
        value = launch['resource_receipt']
        root = Path(launch['cwd']).parent
        ref = Path(value).name
        require(root.is_absolute() and root.name == e.root.name and '..' not in root.parts
                and value == str(root / ref) and re.fullmatch(r'resources(?:-[\w.-]+)?\.json', ref),
                '门禁引用不属于启动目录')
    if not gates:
        return None, bool(ref)
    for g in gates.values():
        require(type(g['allowed']) is bool and g.get('status', 'allowed' if g['allowed'] else 'rejected')
                in (('allowed',) if g['allowed'] else ('rejected', 'needs_cpu_choice')), '门禁状态冲突')
    missing = bool(ref and ref not in gates)
    if missing and all(g['allowed'] for g in gates.values()):
        return None, True
    if len(gates) == 1:
        selected = next(iter(gates.values()))
    else:
        if all(g.get('finished_at') for g in gates.values()):
            order = {k: datetime.fromisoformat(g['finished_at'].replace('Z', '+00:00'))
                     for k, g in gates.items()}
        elif ref in gates:
            order = {ref: 1}
        else:
            require(all(re.fullmatch(r'resources-[0-9]+(?:T[0-9]+Z)?\.json', k) for k in gates), '无法确定最后门禁')
            order = {k: int(re.sub(r'\D', '', k)) for k in gates}
        require(len(set(order.values())) == len(order), '门禁顺序不唯一')
        latest = max(order, key=order.get)
        require(ref not in gates or ref == latest, '启动引用与最后门禁不符')
        selected = gates[latest]
    if not selected['allowed']:
        return dict(selected, status=selected.get('status', 'rejected')), missing
    if ref and not missing:
        threads = e.obj('configuration/model.json').get('sysconf', {}).get('esl_top_thread_cnt')
        require(selected.get('status') == 'allowed' and selected.get('reasons') == []
                and type(selected.get('final_threads')) is int and selected['final_threads'] == threads,
                '引用的门禁与实际配置不符')
        begin, finish, start = (datetime.fromisoformat(t.replace('Z', '+00:00')) for t in
                                (selected['started_at'], selected['finished_at'], launch['utc']))
        require(begin <= finish <= start, '门禁时间与启动不符')
        stamp = re.fullmatch(r'resources-(\d{8}T\d{6})(\d{9})Z\.json', ref)
        if stamp:
            created = datetime.strptime(stamp[1] + stamp[2][:6] + '+0000', '%Y%m%dT%H%M%S%f%z')
            require(created <= begin, '门禁编号与时间不符')
    return None, missing


def retention(e, receipt):
    copies = [e.obj('preserved/retention-' + name + '.json')
              for name in ('source-before', 'source-after', 'copy')]
    if not all(copies):
        return 'INCOMPLETE'
    if len({canonical(m) for m in copies}) != 1 or receipt.get('errors'):
        return 'FAILED'
    expected = copies[0]
    require(set(expected) == {'log', 'run_log', 'log_ca'}, '保全清单范围')
    complete = True
    nonempty = False
    for name, entries in expected.items():
        directory = e.root / 'preserved' / name
        require(directory.resolve() == directory, '保全目录越界')
        if not directory.is_dir():
            complete = False
            continue
        actual = manifest(directory)
        if canonical(actual) != canonical(entries):
            return 'FAILED'
        for path, item in actual.items():
            if item['type'] == 'file':
                e.files[f'preserved/{name}/{path}'] = item['sha256']
                nonempty |= item['bytes'] > 0
    return 'PASSED' if complete and nonempty else 'INCOMPLETE'


def exits(e, route, raw):
    launch = e.obj('launch.json')
    status = e.obj('status.json')
    end = e.obj('natural-exit.json')
    cwd = launch.get('cwd') or e.read('cwd.txt')
    command = launch.get('command')
    argv = e.read('argv.nul')
    if argv:
        command = argv.rstrip('\0').split('\0')
    codes = {}
    for key in ('exitcode', 'app-exitcode', 'retention-exitcode', 'retention-check-exitcode'):
        text = e.read(key)
        if text is not None:
            codes[key] = int(text)
    for key, r in [('status.json', status), ('natural-exit.json', end)]:
        if not r:
            continue
        if 'cwd' in r:
            require(Path(r['cwd']).parent.name == e.root.name, 'cwd 跨轮')
        if launch:
            for field in ('cwd', 'command', 'utc', 'child'):
                require(canonical(r[field]) == canonical(launch[field]), key + ' 身份冲突')
        if launch and 'resource_receipt' in r:
            require(r['resource_receipt'] == launch.get('resource_receipt'), '终态与启动门禁引用冲突')
        if 'result' in r and raw:
            require(canonical(r['result']) == canonical(raw), key + ' 数值来源冲突')
        if 'root' in r:
            require(Path(r['root']).name == e.root.name, '终态跨轮')
        if 'returncode' in r:
            codes[key + ':returncode'] = r['returncode']
        if 'exit_code' in r:
            codes[key] = r['exit_code']
    require(all(type(v) is int and -255 <= v <= 255 for v in codes.values()), '退出码')
    start = launch.get('utc') or e.read('started-at')
    finish = end.get('finished_at') or e.read('finished-at')
    wall = None
    supervised = route == 'sim' and status.get('state') == 'exited'
    if supervised:
        start, finish = status.get('started_at'), status.get('finished_at')
        if number(start) and number(finish):
            wall = finish - start
            require(wall >= 0, '监督器时间顺序')
    elif start and finish:
        def date(t):
            t = re.sub(r'(\.\d{6})\d{1,3}Z$', r'\1Z', t)
            return datetime.fromisoformat(t.replace('Z', '+00:00'))
        wall = (date(finish) - date(start)).total_seconds()
        require(wall >= 0, '时间顺序')
    receipt = e.obj('preserved/retention-receipt.json')
    kept = None
    if route == 'npusim':
        if receipt:
            kept = retention(e, receipt)
            require(Path(receipt['destination']).parent.name == e.root.name, '保全收据跨轮')
            for k in ('app_rc', 'retention_rc'):
                require(type(receipt[k]) is int, k)
                codes[k] = receipt[k]
        complete = (all(k in codes for k in ('exitcode', 'app-exitcode', 'retention-exitcode',
                                              'retention-check-exitcode'))
                    and receipt.get('all_manifests_equal') is True and kept == 'PASSED')
    elif supervised:
        complete = (wall is not None and status.get('model_started') is True and status.get('root')
                    and 'returncode' in status and 'exitcode' in codes and type(status.get('pid')) is int
                    and status['pid'] > 0 and status.get('gate_exit') == 0)
    elif launch or end:
        complete = (route == 'CAModel' and bool(launch) and wall is not None
                    and 'exitcode' in codes and 'natural-exit.json' in codes
                    and end.get('state') == 'finished' and launch.get('model_started') is True
                    and end.get('natural_exit') == 'observed by bash wait; no timeout/kill/reset')
    else:
        complete = wall is not None and ('app-exitcode' if route == 'CAModel' else 'exitcode') in codes
    failed = any(codes.values()) or status.get('state') == 'failed' or any(
        r.get('natural_exit') is False or r.get('numeric') == 'failed' for r in (status, end))
    failed |= any(r.get(k) for r in (status, end) for k in ('signal', 'timed_out', 'killed', 'error'))
    failed |= bool(kept == 'FAILED' or status.get('case_drift') or status.get('gate_exit')
                   or status.get('state') in ('killed', 'aborted', 'error', 'timeout')
                   or status.get('numeric_validation') == 'failed')
    if status and not supervised and status.get('state') not in (None, 'finished'):
        complete = False
    if receipt and (route != 'npusim' or receipt.get('all_manifests_equal') is False):
        failed = True
    started = bool(start or codes or launch) or None
    for r in (status, launch, end):
        if 'model_started' in r:
            require(type(r['model_started']) is bool and (r['model_started'] or not started),
                    '未启动与执行记录冲突')
        if 'numeric' in r:
            require(r['numeric'] in ('passed', 'failed', 'not_executed', 'unverified'), 'numeric')
            if r['numeric'] == 'not_executed':
                require(not raw.get('checks'), '未比较却有检查结果')
    if status.get('finished_at') and finish:
        require(status['finished_at'] == finish, '收尾时间冲突')
    gate, missing_gate = final_gate(e, launch)
    if gate and not started:
        require(not any((e.root / k).exists() for k in ('app.pid', 'model.stdout.log',
                'work/instr.bin', 'app.stdout', 'instr.bin')), '阻断与启动证据冲突')
    if gate and started:
        failed = True
    elif gate:
        started = False
    return dict(keeping=kept, missing_gate=missing_gate, gate_conflict=bool(gate and started),
                route=route, started=started, command=command, cwd=cwd, started_at=start,
                finished_at=finish, host_seconds=wall, exit_codes=codes,
                exit_code=codes.get('exitcode', codes.get('app-exitcode')),
                status='FAILED' if failed else 'PASSED' if complete else 'INCOMPLETE'), gate


def environment(e, raw, cwd):
    info = e.obj('launch-environment.json')
    env = info.get('env', {})
    config = e.obj('configuration/model.json')
    sha = e.files.get('configuration/model.json')
    path = env.get('CAMODEL_CONFIG_PATH')
    threads = config.get('sysconf', {}).get('esl_top_thread_cnt')
    if info:
        require(cwd and path == str(Path(cwd).parent / 'configuration/model.json')
                and sha and sha == info['config_sha256'] and type(threads) is int
                and threads > 0 and str(threads) == env['A6_MODEL_THREADS'], '运行配置冲突')
    stamp = e.read('model-config.sha256')
    if stamp:
        require(sha == stamp.split()[0], '配置 SHA 冲突')
    return dict(soc=env.get('ESL_SOC_VERSION'), mode=env.get('CAMODEL_SIM_TYPE'),
                model_libraries=raw.get('model_libraries'), config_path=path,
                config_sha256=sha, configured_threads=threads, effective_threads=None)


def performance(e, run, raw):
    p = e.obj('performance.json')
    summary = e.obj('summary.json')
    result = dict(status='MISSING', kernels=[], ticks=None, cycles=None,
                  frequency_ghz=None, estimated_us=None, reason='未取得可绑定的性能记录')
    if not p and not summary:
        return result
    require(run['started'] and not (p and summary), '未启动或性能来源不唯一')
    trace = e.read('work/instr.bin', binary=True)
    require(trace and (e.root / 'work/instr.bin').stat().st_size > 0, '缺少 trace')
    if summary:
        require(summary.get('instr_sha256', trace) == trace, '摘要 trace 冲突')
        # The SDK summary is not an independent launch map or clock-domain receipt.
        # Keep the submitted field as a claim only, never as target cycles.
        info = summary['kernel_info']
        ticks = info.get('kernel_total_clocks')
        require(type(ticks) is int and ticks > 0, '摘要计数')
        result.update(status='PARTIAL', scope='unverified_summary',
                      reported_clocks=ticks, unmatched=summary.get('unmatched'),
                      reject=summary.get('reject'),
                      reason='缺少独立 CA 目标 launch、完整配对或实际时钟域证明')
        return result
    require(p['status'] == 'PARTIAL' and run['cwd'], '不是部分区间或无运行身份')
    root = Path(run['cwd']).parent
    require(root.name == e.root.name, '运行身份不符')
    config = e.files['configuration/model.json']
    if 'source' in p:
        src = p['source']
        require(src['run_root'] == str(root) and src['instr_bin'] == str(root / 'work/instr.bin')
                and src['instr_bin_sha256'] == trace and src['model_config_sha256'] == config
                and src['model_config'] == str(root / 'configuration/model.json'), '性能来源不符')
        w = p['scope']
        start, stop, span = w['tick_start_min'], w['tick_end_max'], w['span_ticks']
        info = p['kernel_info']
        counts = p['decode_stats']['sim_counters']
    else:
        require(p['source_run'] == str(root) and p['decoder_exitcode'] == 0,
                '解码来源或退出不符')
        if not raw:
            result['reason'] = '缺用例原结果，不能核对性能来源'
            return result
        manifest = e.obj('source-manifest-before.json')
        for key in ('work/instr.bin', 'configuration/model.json', 'work/result.json'):
            require(manifest[str(root / key)]['sha256'] == e.files[key], key + ' SHA 冲突')
        require(canonical(p['numeric']['checks']) == canonical(raw['checks']), '跨轮 checks')
        w = p['instruction_window']
        start, stop, span = w['start_tick'], w['end_tick'], w['sdk_cycles_ticks']
        info = p['KernelInfo']
        counts = p['stats']['helper_counters']
    require(all(type(x) is int and x >= 0 for x in (start, stop, span, info['exec_time_ticks']))
            and stop - start == span == info['exec_time_ticks'] and span > 0
            and all(type(x) is int and x >= 0 for x in counts.values()), '区间或配对统计冲突')
    result.update(status='PARTIAL', scope='matched_instruction_window', ticks=span,
                  start_tick=start, end_tick=stop, pairing=counts,
                  reason='仅全记录匹配区间，未证实独立 kernel 边界和频率')
    return result


def sim_tasks(e, root, env):
    plan = e.obj('manifest.json')
    tasks = plan.get('expected_tasks')
    if not tasks:
        return 'INCOMPLETE'
    require(plan['root'] == root and plan['configuration_sha256'] == env['config_sha256'],
            '任务清单与运行身份冲突')
    seen = {key: set() for key in tasks}
    for t in tasks.values():
        require(type(t['blocks']) is int and t['blocks'] > 0 and t['type'] in ('AIC', 'AIV'), '任务范围')
    for path in sorted((e.root / 'log_ca').glob('*.instr_log.dump')):
        for line in e.read(str(path.relative_to(e.root))).splitlines():
            if ', done+' not in line:
                continue
            fields = dict(re.findall(r'(\w+): (\d+)', line))
            key = fields['taskId']
            task = tasks[key]
            block = int(fields['blkID'])
            if (any(int(fields[k]) != task.get(k, 0) for k in ('rtsqId', 'streamId', 'subtaskId'))
                    or int(fields['blkDim']) != task['blocks'] or block >= task['blocks']
                    or block in seen[key] or int(fields['start']) >= int(fields['tick'])
                    or fields['subcore'] != {'AIC': '0', 'AIV': '1'}[task['type']]):
                return 'FAILED'
            seen[key].add(block)
    return 'PASSED' if all(len(seen[k]) == t['blocks'] for k, t in tasks.items()) else 'INCOMPLETE'


def bind(e, run, raw, check, env):
    route, name = run['route'], raw.get('operator')
    status = e.obj('status.json')
    root = None
    ready = False
    if route == 'sim':
        root = status.get('root') or e.obj('manifest.json').get('root')
        text, errors = e.read('model.stdout.log'), e.read('model.stderr.log')
        ready = bool(root and errors is not None and 'SoC sub 0 0 all tasks are finished!' in (text or '').splitlines())
    elif route == 'npusim':
        receipt = e.obj('preserved/retention-receipt.json')
        cwd = receipt.get('cwd')
        root = str(Path(receipt['destination']).parent) if receipt else None
        outer = e.read('run.log') or ''
        errors, text = outer, None
        if receipt:
            require(cwd in (root, str(Path(root) / 'work')) and run['cwd'] in (None, cwd),
                    '保全工作目录冲突')
            run['cwd'] = cwd
        if root and receipt.get('actual_CAMODEL_LOG_PATH'):
            archive = Path(receipt['actual_CAMODEL_LOG_PATH']).parent.parent
            require(archive.parent == Path(root) / 'profile' and '..' not in archive.parts
                    and receipt['actual_CAMODEL_LOG_PATH'] == receipt['sources']['log_ca']
                    and receipt['destination'] == str(Path(root) / 'preserved')
                    and receipt['sources']['log_ca'] == str(archive / 'record/log_ca')
                    and all(receipt['sources'][k] == str(Path(cwd) / k) for k in ('log', 'run_log')),
                    '归档与保全来源不一致')
            text = e.read(f'profile/{archive.name}/npusim.log')
            ready = str(archive) in outer
            logged = [parse(l.split(' ', 1)[1]) for l in (text or '').splitlines()
                      if l.startswith('RETENTION_RECEIPT ')]
            if logged:
                require(canonical(logged) == canonical([receipt]), '内层保全收据冲突')
    else:
        cmd = run['command']
        launch = e.obj('launch.json')
        if launch:
            root = str(Path(run['cwd']).parent)
            if not raw:
                # Receipts checked by exits() identify logs, never a replacement result.
                names = {r['result']['operator'] for r in (status, e.obj('natural-exit.json'))
                         if (r.get('result') or {}).get('operator')}
                require(len(names) <= 1, '监督器日志身份冲突')
                if not names:
                    run['tasks'] = 'INCOMPLETE'
                    if run['status'] == 'PASSED':
                        run['status'] = 'INCOMPLETE'
                    return
                name = names.pop()
                require(cmd and cmd == launch['command'] and launch['child']['cwd'] == run['cwd']
                        and launch['child']['argv'] in (cmd, cmd + ['']), '启动日志身份冲突')
            require(re.fullmatch(r'[\w-]+', name), '程序身份')
            text, errors = e.read(name + '.stdout'), e.read(name + '.stderr')
            ready = (bool(raw) and bool(cmd) and launch['child']['cwd'] == run['cwd']
                     and launch['child']['argv'] in (cmd, cmd + ['']) and errors is not None
                     and e.obj('natural-exit.json').get('result') == raw)
        else:
            text, errors = e.read('app.stdout'), e.read('app.stderr')
            pid = e.read('app.pid')
            if run['cwd']:
                root = str(next(x for x in Path(run['cwd']).parents if x.name == e.root.name))
            ready = bool(cmd and cmd[0] and pid and int(pid) > 0 and root and errors is not None
                         and 'model-config.sha256' in e.files)
    if root:
        require(Path(root).is_absolute() and Path(root).name == e.root.name, '跨轮运行目录')
    text = text or ''
    lines = text.splitlines()
    paths = re.findall(r'(?m)^\[camodel_config\] Loaded config from: (.*?)(?: \(.*)?$', text)
    overrides = re.findall(r'(?m)^\[camodel_config\] Override esl_top_thread_cnt = (\d+)\b', text)
    if paths and root:
        require(set(paths) == {root + '/configuration/model.json'}, '模型加载路径不符')
        env['config_path'] = paths[0]
        if overrides and env['configured_threads']:
            require(set(map(int, overrides)) == {env['configured_threads']}, '实际线程与配置冲突')
            env['effective_threads'] = int(overrides[0])
    ready = bool(ready and paths and env['effective_threads'])
    closed = ('ESL_TOP: parallel threads joined' in lines and 'ESL_TOP: system destructed' in lines
              and (route == 'sim' or '[INFO] Model stopped successfully.' in lines))
    faults = re.search(r'CASE_NUMERIC_FAIL\b|Segmentation fault|SIGSEGV|Fatal Python error|'
                       r'Traceback \(most recent call last\):', text + '\n' + (errors or ''))
    if faults:
        if check['status'] == 'PASSED' and 'CASE_NUMERIC_FAIL' in faults.group():
            check['status'] = 'FAILED'
        run['status'] = 'FAILED'
    elif run['status'] == 'PASSED' and not (ready and closed):
        run['status'] = 'INCOMPLETE'
    if route == 'sim':
        tasks = sim_tasks(e, root, env) if ready else 'INCOMPLETE'
    else:
        done = re.search(r'(?m)^SoC sub \d+ \d+ all tasks are finished!$', text)
        tasks = 'PASSED' if ready and done else 'INCOMPLETE'
    run['tasks'] = tasks
    if check['status'] != 'PASSED':
        return
    bound = (ready and raw.get('run_id') == e.root.name and bool(name)
             and status.get('result') == raw and status.get('numeric') == 'passed')
    if route != 'sim' and name in ('fa', 'gemm'):
        logged = [parse(l[6:]) for l in lines if l.startswith('CHECK ')]
        if logged:
            require(canonical(logged) == canonical(check['outputs']), '原始输出检查冲突')
        bound = (ready and bool(logged) and lines.count('CASE_NUMERIC_PASS ' + name) == 1
                 and any(k.endswith('/checks.json') for k in e.files))
    elif route != 'sim' and name == 'add_one':
        bound = ready and 'KERNEL_START' in lines and lines.count('TRITON_VECTOR_ADD_PASS') == 1
    if route == 'sim' and status.get('numeric_validation') == 'not_available_in_original_case':
        bound = False
    if not bound:
        check['status'] = 'INCOMPLETE'


def build(root, route, goal):
    require(route in ROUTES and goal in GOALS, '入口或目标无效')
    e = Evidence(root)
    cwd = e.read('cwd.txt')
    folder = Path('work')
    if cwd and route == 'CAModel':
        path = Path(cwd)
        require(path.is_absolute() and '..' not in path.parts, 'cwd 无效')
        roots = [x for x in path.parents if x.name == e.root.name]
        require(len(roots) == 1, 'cwd 不属于本轮')
        folder = path.relative_to(roots[0])
    raw = e.obj(str(folder / 'result.json'))
    check = comparisons(e, raw, folder)
    run, gate = exits(e, route, raw)
    env = environment(e, raw, run['cwd'])
    perf = performance(e, run, raw)
    error = raw.get('error')
    require(not (gate and not run['started'] and raw), '未启动却有用例结果')
    if raw.get('seconds') is not None:
        require(number(raw['seconds']), '用例耗时无效')
    run['case_seconds'] = raw.get('seconds')
    bind(e, run, raw, check, env)
    evidence = sorted(e.files)
    if error and ('ModuleNotFoundError:' in error or 'ImportError:' in error):
        verdict = ('FAILED', 'import', 'IMPORT_ERROR', error.strip().splitlines()[-1])
    elif check['status'] == 'FAILED':
        verdict = ('FAILED', 'correctness', 'CHECK_FAILED', '原比较器报告输出未通过')
    elif run['gate_conflict']:
        verdict = ('FAILED', 'preflight', 'GATE_CONFLICT', '最终门禁拒绝却存在执行证据')
    elif run['keeping'] == 'FAILED':
        verdict = ('FAILED', 'retention', 'RETENTION_FAILED', '保全清单或副本不一致')
    elif error or run['status'] == 'FAILED' or raw.get('numeric_pass') is False:
        verdict = ('FAILED', 'execution', 'RUN_FAILED',
                   error.strip().splitlines()[-1] if error else '存在失败收据，根因未确认')
    elif gate:
        verdict = ('BLOCKED', 'preflight', gate['status'], str(gate.get('reasons') or gate['status']))
    elif run['missing_gate']:
        verdict = ('INCOMPLETE', 'preflight', 'GATE_MISSING', '缺本轮启动引用的门禁收据')
    elif run['keeping'] == 'INCOMPLETE':
        verdict = ('INCOMPLETE', 'retention', 'RETENTION_MISSING', '缺保全清单或实际副本')
    elif run['status'] != 'PASSED':
        verdict = ('INCOMPLETE', 'execution', 'EXECUTION_INCOMPLETE', '缺少启动、同轮模型或收尾证据')
    elif run['tasks'] != 'PASSED':
        verdict = (run['tasks'], 'execution', 'TASK_EVIDENCE', '目标任务完成证据不完整或冲突')
    elif goal != 'execution' and check['status'] != 'PASSED':
        verdict = ('INCOMPLETE', 'correctness', 'CHECK_MISSING', '缺完整数值比较')
    elif goal == 'performance' and perf['status'] != 'COMPLETE':
        verdict = ('INCOMPLETE', 'performance', 'PERF_INCOMPLETE', perf['reason'])
    else:
        verdict = None
    failure = None
    if verdict:
        status, stage, code, message = verdict
        failure = dict(stage=stage, code=code, message=message, evidence=evidence)
    return dict(schema_version=1, run_id=e.root.name, status=status if verdict else 'SUCCESS',
                case=dict(operator=raw.get('operator'), config=raw.get('config'), goal=goal),
                environment=env, execution=run, correctness=check, performance=perf,
                failure=failure, artifacts=e.files)


def describe(r):
    c, p, x = r['correctness'], r['performance'], r['execution']
    env = r['environment']
    lines = [f"{r['run_id']}：{r['status']}（{x['route']} / {r['case']['goal']}）",
             f"环境：{env['soc'] or '未知'}，模式 {env['mode'] or '未知'}，"
             f"配置/实际线程 {canonical(env['configured_threads'])}/{canonical(env['effective_threads'])}",
             f"执行：{x['status']}，退出码 {x['exit_codes']}，宿主秒 {canonical(x['host_seconds'])}",
             f"数值：{c['status']}，比较输出 {len(c['outputs'])} 项"]
    for o in c['outputs']:
        lines.append(f"  {o['name']}：{o['elements']} 元素，最大绝对误差 {o['max_abs_error']}，通过={o['passed']}")
    lines.append(f"性能：{p['status']}，ticks={canonical(p['ticks'])}，cycles={canonical(p['cycles'])}，"
                 f"估计微秒={canonical(p['estimated_us'])}。{p['reason'] or ''}")
    if r['failure']:
        lines.append(f"原因：{r['failure']['stage']} / {r['failure']['message']}")
    return '\n'.join(lines) + '\n'
