"""Copy logs synchronously after USER_APP exits, before the SDK cleans up.

Only for a verified SDK contract: cwd/log, cwd/run_log, CAMODEL_LOG_PATH.
No launcher, SDK imports, cleanup, or performance interpretation.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat


def manifest(root):
    """Record directories, symlink targets and regular-file bytes/SHA-256."""
    entries = {}

    def visit(directory):
        for path in sorted(directory.iterdir()):
            relative = path.relative_to(root).as_posix()
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                entries[relative] = {'type': 'symlink', 'target': os.readlink(path)}
            elif stat.S_ISREG(info.st_mode):
                digest = hashlib.sha256()
                with path.open('rb') as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        digest.update(chunk)
                entries[relative] = {'type': 'file', 'bytes': info.st_size,
                                     'sha256': digest.hexdigest()}
            elif stat.S_ISDIR(info.st_mode):
                entries[relative] = {'type': 'directory'}
                visit(path)
            else:
                raise ValueError(f'unsupported special entry: {path}')

    visit(root)
    return entries


def preserve(output, app_exit):
    """Best-effort copy of every available source; app and retention are separate."""
    output = Path(output).absolute()
    model_path = os.environ.get('CAMODEL_LOG_PATH')
    sources = {'log': Path.cwd() / 'log', 'run_log': Path.cwd() / 'run_log',
               'log_ca': Path(model_path).absolute() if model_path else None}
    receipt = {
        'started': datetime.now(timezone.utc).isoformat(),
        'cwd': str(Path.cwd()), 'app_rc': app_exit, 'retention_rc': 1,
        'destination': str(output), 'actual_CAMODEL_LOG_PATH': model_path,
        'sources': {name: str(path) if path is not None else None
                    for name, path in sources.items()},
        'all_manifests_equal': False, 'errors': [],
    }
    errors = receipt['errors']
    # Never merge into old evidence or recursively copy the output into itself.
    try:
        target = output.resolve()
        for source in sources.values():
            if source is not None:
                source = source.resolve()
                if (target == source or source in target.parents or
                        target in source.parents):
                    raise ValueError(f'output overlaps source: {source}')
        output.mkdir()
    except (OSError, ValueError) as error:
        errors.append(f'output: {error}')
        return receipt  # CLI emits the failure; do not overwrite an old receipt.

    def save(name, value):
        try:
            with (output / name).open('x', encoding='utf-8') as stream:
                json.dump(value, stream, ensure_ascii=True, indent=2)
                stream.write('\n')
        except OSError as error:
            errors.append(f'{name}: {error}')

    def snapshot(paths, phase):
        result = {}
        for name, path in paths.items():
            try:
                if path is None:
                    raise ValueError('CAMODEL_LOG_PATH is missing or empty')
                if not path.is_dir():
                    raise ValueError(f'required source directory missing: {path}')
                result[name] = manifest(path)
            except (OSError, ValueError) as error:
                errors.append(f'{phase}/{name}: {error}')
        return result

    before = snapshot(sources, 'before')
    save('retention-source-before.json', before)
    for name, source in sources.items():
        if source is None:
            continue
        try:
            shutil.copytree(source, output / name, symlinks=True,
                            copy_function=shutil.copy2)
        except (OSError, ValueError) as error:
            errors.append(f'copy/{name}: {error}')
            # Keep partial output and attempt the remaining independent sources.
    copied = snapshot({name: output / name for name in sources}, 'copy')
    after = snapshot(sources, 'after')
    save('retention-copy.json', copied)
    save('retention-source-after.json', after)
    receipt['all_manifests_equal'] = (
        before == copied == after and set(before) == set(sources))
    if not receipt['all_manifests_equal']:
        errors.append('source/copy changed, missing or mismatched')
    if not any(item['type'] == 'file' and item['bytes'] > 0
               for entries in copied.values() for item in entries.values()):
        errors.append('no nonempty regular log files (checked after copying)')
    receipt['finished'] = datetime.now(timezone.utc).isoformat()
    receipt['retention_rc'] = 1 if errors else 0
    save('retention-receipt.json', receipt)
    if errors:
        receipt['retention_rc'] = 1
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True,
                        help='new directory outside all SDK cleanup sources')
    parser.add_argument('--app-exit', type=int, required=True,
                        help='original app exit status; does not control helper exit')
    args = parser.parse_args()
    receipt = preserve(args.output, args.app_exit)
    print('RETENTION_RECEIPT ' + json.dumps(receipt), flush=True)
    return receipt['retention_rc']


if __name__ == '__main__':
    raise SystemExit(main())
