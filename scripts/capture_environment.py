"""Snapshot only explicit launch settings; never serialize the process environment."""
import argparse
import hashlib
import json
import os
from pathlib import Path

KEYS = ('ESL_SOC_VERSION', 'ESL_HARDWARE_VERSION', 'CAMODEL_SIM_TYPE',
        'CAMODEL_CALL_TYPE', 'NPU_USE_MODEL', 'CAMODEL_CONFIG_PATH', 'A6_MODEL_THREADS')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-dir', required=True, type=Path)
    parser.add_argument('--route', required=True, choices=('sim', 'CAModel', 'npusim'))
    args = parser.parse_args()
    root = args.run_dir.resolve()
    cfg = root / 'configuration/model.json'
    env = {key: os.environ[key] for key in KEYS if key in os.environ}
    if args.route == 'npusim' and 'A6_SIM_SOC' in os.environ:
        env['A6_SIM_SOC'] = os.environ['A6_SIM_SOC']
    if (args.run_dir.is_symlink() or not Path.cwd().is_relative_to(root)
            or cfg.resolve() != cfg or env.get('CAMODEL_CONFIG_PATH') != str(cfg)):
        parser.error('启动目录或配置路径不符')
    try:
        data = cfg.read_bytes()
        threads = json.loads(data)['sysconf']['esl_top_thread_cnt']
        if type(threads) is not int or threads <= 0 or str(threads) != env['A6_MODEL_THREADS']:
            parser.error('启动线程与配置冲突')
        receipt = dict(run_id=root.name, route=args.route, cwd=str(Path.cwd()), env=env,
                       config_sha256=hashlib.sha256(data).hexdigest())
        with (root / 'launch-environment.json').open('x', encoding='utf-8') as out:
            json.dump(receipt, out, sort_keys=True, indent=2)
    except (ValueError, TypeError, KeyError, OSError):
        parser.error('无法留存启动环境，检查配置、权限和已有收据')


if __name__ == '__main__':
    main()
