# 日志与结果判读：先原始证据，后展示摘要

本页只做已存在产物的只读分析，不启动模型、不修改 SDK、不生成第二套指令解析器。两条运行子路径都先按本页核对证据，再进入 [cycle 与模型时间汇总](cycle-performance.md)。

## 1. 分清日志层级

| 来源 | 用途 | 不能据此认定 |
|---|---|---|
| 外层运行日志，例如 `build/run/npusim.log`、终端 dashboard 或服务镜像 | 观察阶段、寻找归档入口、定位包装器问题 | 用户 stdout 字段完整、JSON 完整、设备计数完整 |
| 当前 attempt 的内层原始日志，例如 `build/run/profile/npusim_*/npusim.log` | 读取用户程序完整输出、模型错误及收尾原文 | 单条 PASS 覆盖全部用例、退出 0 证明数值通过 |
| 当前 attempt 的二进制快照、结构化比较结果及退出收据 | 独立核对数据、精度、设备计数和退出状态 | 文件同名就属于同一轮、多个副本就等于多次执行 |

**判定结果不要使用外层 dashboard 的用户输出摘要；必须回到当前 attempt 的原始日志和结果文件。** 外层日志仍保留用于诊断启动器/转发层，不能因它被截断就删除或忽略包装器错误。

上述文件布局是 npusim record 的一种实例，不是所有版本的固定合同。旧包可能使用 `cannsim_*`；从本轮 argv、收据及实际归档确定内层路径。直接 CAMODEL 没有 npusim dashboard，读取其原 stdout/stderr、任务完成日志和退出收据，不虚构 `profile/npusim_*`。

## 2. dashboard 截断会制造“数字矛盾”

外层展示可能截取用户输出前缀。检查当前 SDK 的 dashboard 转发逻辑（例如 `python/site-packages/npusim/core/public/dashboard.py` 中的 `feed`），确认是否按字符裁剪、裁剪长度以及原始日志是否保留全文；这些细节随版本变化，不当作统一限制。

截断可能切断一个数字、JSON 结构或尾部状态字段，使展示摘要与二进制/结构化产物看似矛盾。必须比较完整原始行；不能补全数字、补括号猜结果，也不能因摘要缺某字段便认定程序没输出。

处理顺序：

1. 绑定当前 attempt 的入口/产物 SHA、argv、运行目录和终态收据，防止新二进制配旧日志。
2. 用 `read_file` 读取该归档的原始日志；多个 `npusim_*` 分别列出和选择，**不要把通配符匹配的多轮日志合并成一次结果**。
3. 比较原始行长度、外层展示前缀和二进制/结构化结果，必要时核实际 dashboard 转发源码。
4. 原始日志缺失或不完整时保留“缺证”；不要仅因展示截断重跑已成功模型，也不要用二进制反向伪造原始 stdout。

## 3. 读取原生设备计时示例的 timing.bin

以下示例仅适用于写入方已确认使用此合同的文件：host 将 8 个 `uint64_t` 按小端写出，共 **64 字节**，按 `<8Q` 解码，字段及 magic/version 与下列检查一致。其它载荷须先核写入方布局和字节序，不自动套用。`od -An -tx8` 使用读取机器的本机字节序，可用于同端快速检查，不是可移植的字节序证明。

在已完成的运行上，将 `RUN` 设置为准确运行目录、`ARCHIVE` 设置为其中本轮唯一归档；通过 `terminal` 执行以下只读检查。这里不使用 glob 混合日志：

```bash
RUN=/absolute/path/to/build/run
ARCHIVE="$RUN/profile/npusim_<本轮时间和程序名>"
python - "$RUN" "$ARCHIVE" <<'PY'
from pathlib import Path
import json
import re
import struct
import sys

run, archive = (Path(x).resolve() for x in sys.argv[1:])
if run not in archive.parents:
    raise ValueError('归档不属于所选运行目录，请重新核对 attempt')
data = (run / 'timing.bin').read_bytes()
if len(data) != 64:
    raise ValueError(f'timing.bin 应为 64 字节，实际 {len(data)}')
v = struct.unpack('<8Q', data)
names = ('baseline_start', 'baseline_end', 'baseline_delta',
         'start', 'end', 'delta', 'magic', 'version')
values = dict(zip(names, v))
valid = (v[6] == 0x54494d494e473031 and v[7] == 1 and
         v[0] > 0 and v[1] > v[0] and v[2] == v[1] - v[0] and
         v[3] >= v[1] and v[4] > v[3] and v[5] == v[4] - v[3])
if not valid:
    raise ValueError(f'计时布局/标记/起止/差值无效: {values}')
log = archive / 'npusim.log'
lines = [line.strip() for line in log.read_text(encoding='utf-8').splitlines()
         if line.strip().startswith('DEVICE_TIMING ')]
if len(lines) != 1:
    raise ValueError(f'期望本轮单次计时行，实际 {len(lines)}；逐 launch 核查')
fields = dict(re.findall(r'(\w+)=([^\s]+)', lines[0]))
if fields.get('status') != 'VALID_RAW' or fields.get('sentinel_replaced') != 'yes':
    raise ValueError('原始计时行状态无效或不完整')
for name in names[:6]:
    if int(fields[name]) != values[name]:
        raise ValueError(f'原始日志与 timing.bin 不一致: {name}')
print(json.dumps({'timing_file': str(run / 'timing.bin'),
                  'raw_log': str(log), 'values': values,
                  'domain': fields.get('domain'),
                  'frequency_hz': fields.get('frequency_hz'),
                  'raw_log_binary_match': True}, indent=2))
PY
```

该检查只证明计时文件内部有效且与该原始行一致，**不替代运行身份绑定、完整数值校验或自然退出验收**。缺文件、坏长度、坏标记和不一致应明确报错，不生成假的成功结果。

计时布局依次是空窗口起点/终点/差值、目标窗口起点/终点/差值、magic、version。先依据真实写入方核对格式和字节序，不用某一次运行的计数值反推通用格式。

## 4. 四类结果必须分开

- **功能**：完整输出、前后 guards、源保持及原比较器结果。计时有效不证明功能正确。
- **设备计数**：`get_sys_cnt` 的 raw counter 窗口。频率为 `unknown` 时只报原值，不默认是核心 cycles、不套 AIC/AIV 主频，不换算 ns。窗口是否包含 SPR 配置、握手和计数开销须由实际机器码/同步证明；空窗口不能机械扣除。
- **目标指令 trace**：同一 task/core/subcore/指令身份的 popped→completed 模型事件区间。未证实与 SYS_CNT 同时钟域前，不直接相减或相互替代。
- **运行与收尾**：分别读取 USER_APP、npusim/监督器返回码及当前版本 join/destruct/stop 标记。宿主墙钟只代表运行成本，数值 PASS 不覆盖退出异常。

频率、完整 kernel/task cycle 和时钟域换算继续走 [共同性能流程](cycle-performance.md)，本页不另建性能口径。

## 5. 复现性需要独立 attempt 证据

称“重复运行可复现”前，逐轮保留不同的实际启动收据/运行目录、入口与 ELF/host 身份、配置/模式、退出和各自 `timing.bin`，再比较文件长度、SHA 与 8 个字段。主目录和 evidence 目录中的同一文件副本不是两次运行；相同计数也不证明真机性能或频率已知。只有别的 agent 的摘要时标为“对方报告、待核原始 attempt”，不能写成已独立核验。
