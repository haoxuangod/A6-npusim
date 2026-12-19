import argparse
from pathlib import Path

from run_result import Evidence, build, canonical, describe, parse, require


def main():
    parser = argparse.ArgumentParser(description='离线校验；退出 0 仅表示报告操作成功')
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    root = args.run_dir
    try:
        e = Evidence(root)
        request = e.obj('report-request.json')
        require(set(request) == {'route', 'goal'}, '报告参数缺失或无效')
        expected = build(root, **request)
        require(canonical(e.obj('result.json')) == canonical(expected), '报告与证据不一致')
        require(e.read('summary.txt') == describe(expected).strip(), '中文摘要不一致')
        print('报告有效；运行状态：' + expected['status'])
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError,
            OverflowError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
