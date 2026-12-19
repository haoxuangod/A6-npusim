import argparse
from pathlib import Path

from run_result import GOALS, ROUTES, build, canonical, describe, require


def main():
    parser = argparse.ArgumentParser(description='离线生成；退出 0 仅表示报告操作成功')
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('--route', choices=ROUTES, required=True)
    parser.add_argument('--goal', choices=GOALS, default='numeric')
    args = parser.parse_args()
    root = args.run_dir
    try:
        report = build(root, args.route, args.goal)
        summary = describe(report)
        outputs = {'report-request.json': canonical(dict(route=args.route, goal=args.goal)) + '\n',
                   'summary.txt': summary, 'result.json': canonical(report) + '\n'}
        for name in outputs:
            path = root / name
            require(not path.exists() and not path.is_symlink(), '保留已有文件：' + name)
        for name, text in outputs.items():
            with (root / name).open('x', encoding='utf-8') as f:
                f.write(text)
        print(summary, end='')
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError,
            OverflowError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
