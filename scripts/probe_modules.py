"""Inspect required top-level modules without importing them: 0 present, 4 absent, 2 fault."""
import sys

# encodings is initialized by this interpreter before the helper starts. Bootstrap
# from its standard-library location, not from the application's PYTHONPATH.
_application_path = sys.path[:]
sys.path[:] = [sys.modules['encodings'].__path__[0].replace('\\', '/').rsplit('/', 1)[0]]
import sysconfig
_extension_path = sysconfig.get_config_var('DESTSHARED')
if _extension_path:
    sys.path.append(_extension_path)

import argparse
import importlib.machinery as machinery
import os
import re
import stat
import zipimport
import zlib  # zipimport may decompress during find_spec, before check_spec.


def readable(path):
    mode = os.stat(path).st_mode  # Follow links; permission/loop errors must not become absence.
    if stat.S_ISDIR(mode):
        if not os.access(path, os.R_OK | os.X_OK):
            raise PermissionError('搜索目录不可读/不可遍历: ' + path)
        with os.scandir(path) as entries:
            next(entries, None)
    elif stat.S_ISREG(mode):
        with open(path, 'rb') as source:
            source.read(1)
    else:
        raise OSError('无法确认搜索项类型: ' + path)
    return mode


def search_entry(path):
    """Validate a directory, archive/prefix, or genuinely nonexistent search placeholder."""
    try:
        return readable(path)
    except NotADirectoryError:
        # A zipimport search location can be archive.zip/package, not an OS directory.
        parent = path
        while parent != os.path.dirname(parent):
            parent = os.path.dirname(parent)
            try:
                mode = readable(parent)
            except NotADirectoryError:
                continue
            if stat.S_ISREG(mode):
                zipimport.zipimporter(path)  # Validate the real archive, not a virtual origin.
                return stat.S_IFREG  # Verified archive location, distinct from a missing path.
            raise OSError('搜索项不是目录或ZIP位置: ' + path)
        raise
    except FileNotFoundError:
        return None  # Includes the normal nonexistent standard-library ZIP placeholder.


def confirm_absent(name):
    """find_spec can swallow filesystem errors; inspect candidates before reporting absence."""
    for entry in sys.path:
        if not isinstance(entry, str):
            raise RuntimeError('无法确认非字符串搜索项')
        path = os.path.abspath(entry or os.getcwd())
        mode = search_entry(path)
        if mode is None or not stat.S_ISDIR(mode):
            continue
        for suffix in ('', *machinery.all_suffixes()):
            candidate = os.path.join(path, name + suffix)
            try:
                candidate_mode = readable(candidate)
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(candidate_mode):
                for ext in machinery.all_suffixes():
                    try:
                        readable(os.path.join(candidate, '__init__' + ext))
                    except FileNotFoundError:
                        continue
            # A readable candidate that the finder declined is not proven missing.
            raise RuntimeError('模块候选存在但查找未确认: ' + candidate)


def check_spec(spec):
    if spec.origin in ('built-in', 'frozen'):
        return
    if isinstance(spec.loader, zipimport.zipimporter):
        readable(spec.loader.archive)
        spec.loader.get_data(spec.origin)  # Read archive member bytes only, never exec_module.
    elif isinstance(spec.loader, (machinery.SourceFileLoader, machinery.SourcelessFileLoader,
                                  machinery.ExtensionFileLoader)):
        readable(spec.origin)
    elif spec.origin is None and spec.submodule_search_locations is not None:
        for location in spec.submodule_search_locations:
            if search_entry(location) is None and not os.path.exists(location):
                raise RuntimeError('无法确认namespace路径: ' + location)
    else:
        raise RuntimeError('未支持的静态loader，需确认读取合同: ' + repr(spec.loader))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--path', action='append', default=[],
                        help='confirmed application entry search path; replaces helper sys.path[0]')
    parser.add_argument('modules', nargs='*', help='required top-level module names')
    args = parser.parse_args()
    try:
        if any(not os.path.isabs(p) for p in args.path):
            raise ValueError('--path必须为已确认的绝对路径')
        # Executing this helper must not insert its scripts directory into the app's search context.
        # Keep delayed argparse imports in the helper context until parsing is done.
        sys.path[:] = _application_path
        sys.path[:1] = args.path or [os.getcwd()]
        missing = []
        for name in args.modules:
            if not re.fullmatch(r'[A-Za-z_]\w*', name):
                raise ValueError('只接受已确认的顶层模块名: ' + name)
            # Resolve in the application's search context, not this helper's sys.modules.
            # Preserve finder order and propagate finder faults without importing the target.
            spec = None
            for finder in sys.meta_path:
                spec = finder.find_spec(name, None)
                if spec is not None:
                    break
            if spec is None:
                confirm_absent(name)
                missing.append(name)
            else:
                check_spec(spec)
            print('python:', sys.executable, name + ':', None if spec is None else spec.origin)
        if missing:
            print('缺少必要模块: ' + ', '.join(missing), file=sys.stderr)
            return 4
        return 0
    except Exception as exc:
        print('模块探测失败，不能当作缺少模块: ' + str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
