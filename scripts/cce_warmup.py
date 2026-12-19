"""Read only; pass one coherent case and review static candidates before use."""
import argparse
import hashlib
import sys
import ast
import json
from pathlib import Path
import re
import shutil


CALL = r'\baclrtLaunchKernel(?:WithConfig|V2|WithHostArgs)?\([^();]+\)'


def check(paths, scope, target=None):
    sites = []
    files = set()
    for p in paths:
        if p.is_dir():
            files.update(p.iterdir())
            if (p.parent/'common').is_dir():
                files.update((p.parent/'common').iterdir())
        else:
            files.add(p)
    evidence = {}
    configs = []
    def mark(key, line):
        evidence.setdefault(key, []).append(f'{p}:{line}')
    for p in sorted(files):
        if p.suffix not in {'.cpp','.h','.cc','.cce','.c','.sh','.py','.json','.cxx','.hpp'}:
            continue
        try:
            if not p.is_file() or p.stat().st_size > 2**20:
                raise ValueError
            text = p.read_text()
            if p.name == 'config.json':
                cfg = json.loads(text)
                n, w = cfg['iterations'], cfg['warmup_iterations']
                configs.append(type(w) is type(n) is int and 0 < w < n)
                mark('config', 1)
            elif p.suffix == '.py':
                for node in ast.walk(ast.parse(text)):
                    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
                        if ast.unparse(node) == "windows[config['warmup_iterations']:]":
                            mark('discard', node.lineno)
            elif p.suffix == '.sh':
                for i, line in enumerate(text.splitlines(), 1):
                    if re.search('warm.?up|iterations|config.json', line.split('#')[0], re.I):
                        mark('script_hint', i)
            elif p.suffix != '.json':
                code = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"',
                              lambda m: '\n'*m[0].count('\n'), text, flags=re.S)
                compact = re.sub(r'\s+', '', code)
                for m in re.finditer(r'aclrtLaunchKernel\w*\s*\(|<<<|for\s*\([^;]*;[^;]*bench::iterations', code):
                    mark('site', code.count('\n',0,m.start())+1)
                if re.search(r'for\(\w+=0;\w+<bench::iterations;\+\+\w+\)\{(?:(?!pipe_barrier).){0,4096}?\w+(?:<[^;]+>)?\([^;]*\);pipe_barrier\(PIPE_ALL\);\}', compact):
                    mark('loop', 1)
                sites.extend(re.findall(r'aclrtLaunchKernel\w*\(|<<<', compact))
                for call in re.finditer(CALL, compact):
                    if len(call[0].split(',')) < 5:
                        continue
                    stream = call[0][:-1].split(',')[2 if 'With' in call[0] else -1]
                    after = compact[call.end():]
                    if re.match(r'\)*;aclrtSynchronizeStream\('+re.escape(stream)+r'\);(?:auto)?\w+=(?:clock|std::chrono::steady_clock::now)\(\);'+re.escape(call[0])+r';', after):
                        mark('host_pair', 1)
        except (ValueError, KeyError, TypeError, SyntaxError, OSError):
            mark('unresolved', 1)
    internal = configs == [True] and {'loop','discard'} <= evidence.keys()
    status = 'unknown'
    # A failed pair match cannot rule out warmup across multiple launch sites.
    repeated = len(sites) > 1
    if 'unresolved' not in evidence and not repeated:
        if scope == 'window' and internal and len(evidence['loop'])==1 and target is None:
            status = 'internal'
        elif set(evidence) == {'site'}:
            status = 'not_found'
    return dict(target=target, scope=scope, status=status, internal_window=internal,
                evidence=evidence, repeated_launch=repeated,
                host_launch=any(x.startswith('aclrt') for x in sites))


PURPOSES = ('unspecified', 'accuracy', 'performance', 'both')
MODES = ('auto', 'on', 'off')
SCOPES = ('launch', 'window', 'cold')


def policy(scan, purpose, warmup, host_review=None, unwarmed_review=None):
    scope = scan['scope']
    if purpose not in PURPOSES or warmup not in MODES or scope not in SCOPES:
        raise ValueError('invalid warmup policy')
    evidence = scan['evidence']
    if host_review:
        scan = dict(scan, status='host')
    existing = scan['status'] in ('host', 'internal')
    ambiguous = scan['status'] == 'unknown' and not unwarmed_review
    warnings = []
    hint = None
    if 'host_pair' in evidence and not (host_review or unwarmed_review):
        hint = '发现疑似 Host 预热配对，请核实该 entry 的实际分支、参数、同步和计时边界。'
    elif scan['repeated_launch'] and not (host_review or unwarmed_review):
        hint = '发现多处下发，请核实该 entry 的实际分支、参数、同步和计时边界。'
    window_candidate = scan['internal_window'] and not unwarmed_review
    if window_candidate and scope != 'window':
        warnings.append('已有内部窗口预热线索，不证明整次 launch 已热；核实指标与额外开销。')
    if purpose == 'both':
        warnings.append('保留精度路径，性能可能不准确；独立性能运行须另做决策。')
    if existing and warmup != 'auto':
        warnings.append(f'warmup={warmup}：已有预热，不重复注入，也不移除原生预热。')
    if warmup == 'off' and purpose == 'performance' and not existing:
        warnings.append('warmup=off：原样运行，冷或未知状态的性能不能当作稳态。')

    def result(reason, action='original', question=None, eligible=False):
        if warmup == 'on' and not eligible:
            warnings.append('warmup=on 不能覆盖规则：'+reason)
        return dict(scan, purpose=purpose, warmup=warmup, host_review=host_review,
                    unwarmed_review=unwarmed_review, warnings=warnings, reason=reason,
                    action=action, question=question, eligible=eligible, review_hint=hint,
                    review_required=not host_review)

    if scope == 'cold':
        if existing or window_candidate or hint:
            warnings.append('冷启动与已有或疑似预热冲突，不能保证冷态。')
            return result('冷启动不能额外预热', 'wait', '请核实冷态边界或改用其他范围。')
        return result('冷启动不注入')
    if purpose in ('accuracy', 'both'):
        return result('含精度验证，不额外注入')
    if existing:
        return result('已有同范围预热')
    if warmup == 'off':
        return result('仅禁止额外注入')
    if purpose == 'unspecified':
        return result('目的未明', 'wait', '请明确目的：精度、性能还是两者？')
    if hint:
        return result('未知或疑似已有预热', 'wait', hint)
    if scope != 'launch' or not scan['host_launch'] or 'unresolved' in evidence:
        warnings.append('性能可能不准确，不得作为稳态。')
        return result('仅支持完整可读源码且可拦截 Host 的整 launch')
    if ambiguous:
        return result('未知或疑似已有预热', 'wait', '请核实该 entry 是否已有预热。')
    if warmup == 'auto':
        return result('等待明确同意', 'wait', '未识别到有效预热，性能可能不准确，是否注入预热？', True)
    return result('已请求注入，仍需安全审查和审批', 'review', eligible=True)


def reviews(names, confirmed_host, confirmed_unwarmed):
    records = {name: {} for name in names}
    for key, items in [('host_review', confirmed_host), ('unwarmed_review', confirmed_unwarmed)]:
        for item in items:
            entry, _, reason = item.partition(':')
            if entry not in records or not reason.strip() or records[entry]:
                raise ValueError('expected one ENTRY:review per confirmed target')
            records[entry][key] = reason
    return records


def sha(path):
    with Path(path).open('rb') as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1048576), b''):
            h.update(chunk)
        return h.hexdigest()


def plan(source, inputs, library, target, cmd, confirmed_host, confirmed_unwarmed, purpose, warmup, scope):
    if not inputs or not source or not target or not cmd or not all(Path(p).is_file() for p in source):
        raise ValueError('need explicit inputs, source files, targets and -- HOST argv')
    # Resolve at every plan/approval/injection without rewriting argv[0].
    executable = cmd[0] if '/' in cmd[0] else shutil.which(cmd[0])
    if executable is None:
        raise ValueError(f'Host executable not found on PATH: {cmd[0]}')
    app = Path(executable).resolve(strict=True)
    lib = Path(library).resolve(strict=True)
    if re.search(r'[:\s]', str(lib)) or app.stat().st_mode & 0o6000:
        raise ValueError('invalid library or privileged host')
    sources = [Path(p) for p in source]
    if not any(p.suffix in {'.cpp','.c','.cc','.cxx','.cce'} for p in sources):
        raise ValueError('include actual Host source')
    specs = {}
    for item in target:
        name, blocks, api, elf = item.split(':',3)
        if (not re.fullmatch(r'[\w.$-]{1,509}', name) or name in specs or
                not 0 < int(blocks) <= 0xffffffff or
                not re.fullmatch(r'aclrtLaunchKernel(?:V2|WithConfig|WithHostArgs)?', api)):
            raise ValueError('invalid or duplicate target')
        with Path(elf).open('rb') as f:
            if f.read(4) != b'\x7fELF':
                raise ValueError('target must be ELF')
        specs[name] = dict(elf=elf, sha256=sha(elf), blocks=int(blocks), api=api)
    records = reviews(specs, confirmed_host, confirmed_unwarmed)
    for name, spec in specs.items():
        spec.update(records[name])
        spec['preflight'] = policy(check(sources, scope, name), purpose, warmup, **records[name])
    return dict(version=3, cwd=str(Path.cwd()), host=str(app), host_sha=sha(app),
                hook=str(lib), hook_sha=sha(lib), targets=specs,
                hashes={p:sha(p) for p in source+inputs},
                request=dict(source=source,inputs=inputs,library=library,target=target,cmd=cmd,
                             confirmed_host=confirmed_host, confirmed_unwarmed=confirmed_unwarmed,
                             purpose=purpose, warmup=warmup, scope=scope))


def decision(path, review):
    raw = Path(path).read_bytes()
    saved = json.loads(raw)
    current = plan(**saved['request'])
    if json.dumps(saved,sort_keys=True) != json.dumps(current,sort_keys=True) or not isinstance(review,str) or not review.strip():
        raise ValueError('preflight drift or missing safety review')
    if any(not t['preflight']['eligible'] for t in current['targets'].values()):
        raise ValueError('already warm or policy blocked; do not inject')
    return dict(check=str(Path(path).absolute()), check_sha=hashlib.sha256(raw).hexdigest(),
                approved=True, safe_overwrite=review, targets=current['targets'],
                argv=current['request']['cmd']), current


def inject(path, cmd):
    import os
    import subprocess
    import tempfile
    saved = json.loads(Path(path).read_bytes())
    expected, current = decision(saved['check'],saved['safe_overwrite'])
    if json.dumps(saved,sort_keys=True) != json.dumps(expected,sort_keys=True) or saved['approved'] is not True or cmd != expected['argv']:
        raise ValueError('decision or command drift')
    lib, app = current['hook'], Path(current['host'])
    names = current['targets']
    spec = ','.join(f"{n}:{t['sha256']}:{t['blocks']}:{t['api']}" for n,t in names.items())
    def symbols(p):
        return subprocess.check_output(['nm','-D',str(p)],text=True)
    if app.stat().st_mode & 0o6000 or not re.search(r' U aclrtLaunchKernel(?:V2|WithConfig|WithHostArgs)?(?:@|$)',symbols(app),re.M):
        raise ValueError('require reviewed dynamic native host')
    if not lib.endswith('.so') or ' T aclrtLaunchKernelWithConfig' not in symbols(lib):
        raise ValueError('invalid hook')
    print('approved',spec,lib,current['hook_sha'],
          'host',app,file=sys.stderr,flush=True)
    with tempfile.TemporaryFile() as log:
        os.set_inheritable(log.fileno(), True)
        pid = os.fork()
        if pid == 0:
            os.environ.pop('A6_WARM_PREVIOUS',None)
            if 'LD_PRELOAD' in os.environ:
                os.environ['A6_WARM_PREVIOUS'] = os.environ['LD_PRELOAD']
            os.environ.update(A6_WARM_PID=str(os.getpid()),A6_WARM_FD=str(log.fileno()),
                              A6_WARM_SPEC=spec,LD_PRELOAD=(lib+' '+os.getenv('LD_PRELOAD','')).strip())
            os.execve(app,cmd,os.environ)
        rc = os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])
        log.seek(0)
        lines = log.read().decode(errors='replace').splitlines()
    print(f'host_pid={pid} host_rc={rc}',*lines,sep='\n',file=sys.stderr)
    if rc:
        return rc if rc>0 else 128-rc
    if any(l.startswith('failed') for l in lines) or any(
            lines.count(f'{phase}_rc=0 {n}')!=1 for n in names for phase in ('warm','sync','formal')):
        print('injection incomplete',file=sys.stderr)
        return 125
    return 0


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='op',required=True)
    c = sub.add_parser('check')
    c.add_argument('paths', type=Path, nargs='+')
    c.add_argument('--target')

    b = sub.add_parser('plan')
    for key in ('target','source'):
        b.add_argument('--'+key,action='append',required=True)
    b.add_argument('--input',action='append',required=True)
    b.add_argument('--library',required=True)
    for parser in (b, c):
        parser.allow_abbrev = False
        parser.add_argument('--scope', choices=SCOPES, required=parser is c, default='launch')
        parser.add_argument('--purpose', choices=PURPOSES, default='unspecified')
        parser.add_argument('--warmup', choices=MODES, default='auto')
        for flag in ('--confirmed-host', '--confirmed-unwarmed'):
            parser.add_argument(flag, action='append', default=[], metavar='ENTRY:REVIEW')
    d = sub.add_parser('approve',allow_abbrev=False)
    d.add_argument('check')
    d.add_argument('--yes',action='store_true',required=True)
    d.add_argument('--safe-overwrite',required=True)
    i = sub.add_parser('inject')
    i.add_argument('decision')
    for parser in (b,i):
        parser.add_argument('cmd',nargs=argparse.REMAINDER)
    a = p.parse_args()
    if a.op=='inject':
        a.cmd=sys.argv[3:]
    try:
        if a.op in ('plan','inject') and a.cmd[:1]!=['--']:
            p.error('expected -- HOST argv')
        if a.op=='inject':
            return inject(a.decision,a.cmd[1:])
        if a.op=='plan':
            result = plan(a.source,a.input,a.library,a.target,a.cmd[1:],a.confirmed_host,
                          a.confirmed_unwarmed,a.purpose,a.warmup,a.scope)
        elif a.op=='approve':
            result = decision(a.check,a.safe_overwrite)[0]
        else:
            record = reviews([a.target], a.confirmed_host, a.confirmed_unwarmed)[a.target]
            result = policy(check(a.paths,a.scope,a.target), a.purpose, a.warmup, **record)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,OSError,KeyError,TypeError) as e:
        p.error(str(e))


if __name__ == '__main__':
    sys.exit(main())
