# 默认流程：每轮输出 cycle、模型配置与估计执行时间

每次运行后都做本页的轻量汇总，无需再次询问用户是否取性能数据；不默认打开大型 HTML/VF 报告，不为补报表重跑模型。失败、未结束或 PV 模式也输出状态和缺项，不能以 0 周期或空白代替失败。

## 适用的三个运行子 skill

- [npusim 程序运行路径](../execution/npusim/SKILL.md)：正常经 npusim 执行，优先读取本次归档中的 SDK summary/DB；缺少时按当前包的 `report --help` 对已落盘记录后处理，不再次 record。
- [直接 CAModel](../execution/CAModel/SKILL.md)：原生程序执行，读取本轮独立目录 stdout/stderr、模型日志与 trace；仅使用同包离线报告工具，缺工具或 trace 明确报告，不以 npusim 包装重跑。
- [sim 文件加载路径](../execution/sim/SKILL.md)：直接运行 CANN 包内 sim，读取独立 cwd 的模型配置、instr.bin 和任务完成日志，复用同包 SDK 离线 decoder/report，不嵌套 npusim record。

三个执行子 skill 都必须输出下述指令 cycle、模型配置和估计耗时；公用的是取数/换算方法，不是假设每个版本都产同名文件，也不是宣称未实跑的入口已通过。

取数前先按 [日志与结果判读](log-reading.md) 选择本轮原始日志和结果，避免 dashboard 截断或多 attempt 混用。`get_sys_cnt` raw counter 不是本页 SDK 指令 cycle 字段；其频率/时钟域未经核实，不用 AIC/AIV 核频率换算。

## 运行前：确认日志保留方式

npusim/cannsim 的归档不一定包含全部模型文本日志；先核本包的清理时点和实际路径。有官方保留开关时优先使用。若已核实 SDK 等待 USER_APP 结束后清理 `cwd/log`、`cwd/run_log` 及 `CAMODEL_LOG_PATH` 指向的模型日志，使用 [npusim 程序运行片段](../execution/npusim/SKILL.md) 的同步尾部：原 Python 自然退出后、USER_APP 返回前执行 `scripts/preserve_logs.py`。不能等 record 返回后才复制，也不使用后台抢拷、强退或修改 SDK。其他 SDK 路径/顺序不同须先核合同，不强套这三个源；直接 CAModel 和 sim 文件加载路径不套此 npusim 包装。

`--output` 必须是本轮独占、尚不存在且在全部清理源之外的目录。helper 读取实际 USER_APP 的 cwd 和 `CAMODEL_LOG_PATH`，允许辅助目录为空，尽力复制已有日志后再判缺失/全空/不一致。失败保留部分副本与错误收据；目的地碰撞或无法创建时不写旧目录，错误收据输出到内层 stdout，外层仍须以非零状态/缺失收据判失败。

取数前核对 `retention-exitcode`、`retention-check-exitcode`、`preserved/retention-receipt.json` 及三份源前/源后/副本清单。保全通过后，优先读 SDK 产物；缺少原始日志时读取本轮 `preserved/log`、`preserved/run_log`、`preserved/log_ca`，按清单核对文件大小/SHA。保全成功仅证明复制时文件一致且有非空日志，不证明数值、自然退出、目标 kernel 映射、指令配对或核频率完整；这些仍逐项判定。链接只保留链接本身与目标字符串，不保证目标在 SDK 清理后可用。

## 1. 先确认实际模型配置

在本轮运行目录记录以下信息，路径只保存在运行产物，不写死进通用 skill：

- 模式：CA（时序模型）还是 PV（功能模型）。PV 不给准确性能估计。
- 模型实际加载的 `.so` 路径/SHA、SoC，以及本轮配置文件路径和副本/SHA。
- 有效配置：主机线程数、AI core 数、AIC/AIV 核频率、相关时钟域、日志/trace 记录范围。
- 配置来源及消费者证据：当前进程环境/映射、配置加载日志、`Override ...` 日志。外层 shell 的变量不是模型已经使用它的证明。

配置文件随包而异：可能有 `soc_mp.cfg`、`TopologyAndIDMap.cfg`、模型 JSON/TOML。`A6_MODEL_CONFIG` 只是本 skill 的诊断路径约定，不会自动传给模型；`CAMODEL_CONFIG_PATH` 也只有实际模型消费者读取时才有效。当前支持该 JSON 的模型在 `sysconf.esl_top_thread_cnt` 接收线程数，须由 `Override esl_top_thread_cnt` 确认。`A6_MODEL_THREADS` 是期望的宿主线程数，不是核数或 grid；复制/修改 cwd 下的 `soc_mp.cfg` 不足以证明已生效。

换算频率优先取实际配置的 `aic_clk_frequency`/`aiv_clk_frequency`，并与日志、报告的 `frequency_ghz` 核对。SDK 报告器的架构默认频率只是其换算假设，不是实测频率；不一致时保留差异，不混算。不要把全芯片参考时钟当 AIV/AIC 核频率。

## 2. 获取 cycle：优先读取已有 SDK 产物

1. 读取本次生成的逐 kernel `summary.json`，主字段为 `kernel_info.kernel_total_clocks`，并保留 `frequency_ghz`、kernel/launch 身份、核选择和原文件路径。
2. 没有 summary 时，读取同次 SDK SQLite 的 `KernelInfo` 表：`exec_time_ticks`、`frequency_ghz`。这是轻量路径，不需要生成完整图表。
3. 两者都没有时，才对已结束的本轮 trace 做一次离线解码；复用本包的现有报告器/decoder，不另写指令解码器。无记录、解码失败、频率未知时明确输出原因，继续保留原数值/退出判定，不静默给零、不重跑模型。

当前 `npusim.prof_demo` 的来源链：`instr_decoder.py` 写 `KernelInfo.exec_time_ticks`，`reports/summary.py` 将其映射到 `kernel_info.kernel_total_clocks`。更早的 cannsim 包可能不同，先查当前安装源码和 `--help`，不要把另一版本参数直接套用。

### 已有 SQLite：轻量读取和换算

将 `DB` 指向本次**已完成、已隔离目标 kernel** 的 SDK DB；不要把下面命令对准仍在写入的数据库：

```bash
python - "$DB" <<'PY'
import json, math, sqlite3, sys
from pathlib import Path
p = Path(sys.argv[1]).resolve()
con = sqlite3.connect(p.as_uri() + '?mode=ro', uri=True)
try:
    info = dict(con.execute('SELECT KernelInfoAttr, KernelInfoVal FROM KernelInfo'))
finally:
    con.close()
cycles = float(info['exec_time_ticks'])
freq = float(info['frequency_ghz'])
if not math.isfinite(cycles) or cycles <= 0 or not math.isfinite(freq) or freq <= 0:
    raise ValueError('无有效的非空执行区间或正数频率，不能估计性能')
print(json.dumps({
    'source': str(p), 'scope': 'SDK recorded-instruction span',
    'kernel': info.get('name'), 'launch_id': info.get('launch_id'),
    'cycles': cycles, 'frequency_ghz': freq,
    'estimated_ns': cycles / freq, 'estimated_us': cycles / freq / 1000,
    'frequency_basis': 'SDK metadata; must cross-check actual model configuration'
}, ensure_ascii=False, indent=2))
PY
```

该命令只读取 SDK 结果和做单位换算，不重新模拟、不改原 DB。读取/字段/校验失败须显示异常及缺项，不生成看似成功的性能行。

### 只有 instr.bin 时

当前带 `npusim.prof_demo` 的包可离线报告（输出目录必须全新）：

```bash
python -m npusim.prof_demo.cli --help
# 仅在记录宽度、核编号和目标任务范围已核实且适合 CLI 默认参数时使用：
python -m npusim.prof_demo.cli \
    --binary-log "$INSTR_BIN" --arch v121 --output "$NEW_REPORT_DIR"
```

`v121` 仅用于已确认对应架构的模型，不作为所有包默认值。`--no-ticks-to-ns` 的旧兼容口径不是正确的频率换算。需要核数等参数而 CLI 未暴露时，调用**同包 decoder API**，不要改 SDK 或另写 parser：

```python
from pathlib import Path
from npusim.prof_demo.instr_decoder import probe_layout, decode_to_db_file
layout = probe_layout(Path(instr_bin))
decode_to_db_file(Path(instr_bin), Path(new_db), arch=verified_arch,
                  max_cores=verified_max_cores, layout=layout)
```

原始格式有 424 字节 legacy 和 432 字节 explicit-popped 等变体，不能凭 SDK 名称猜。legacy 的 popped 标记可能编码在 core ID 偏移中；核数必须与实际核日志/原始编号交叉确认。默认 32 会使某些 64 核记录别名化。保留 unmatched/reject 计数，不把不完整配对称为完整指令统计。直接 CAMODEL 采用相同离线取数方法，无需为了报告再套一层 npusim 执行。

## 3. 统计范围和时间换算

- **SDK 指令周期**：目标 kernel 的 `max(ExecInstrTickEnd)-min(ExecInstrTickStart)`；使用跨核整体跨度，不把各核周期相加。
- **任务周期（有完成日志时另列）**：同一 task/launch 所有预期 block 的 `max(done.tick)-min(done.start)`，先确认全部 block 已完成。它含指令记录窗口之外的准备/收尾，不与 SDK 指令跨度混称。
- **整模型/芯片 cycle**：可能含 warmup、多个任务及其它时钟域；不直接当目标 kernel latency，也不能靠减去另一个时钟域的 warmup 得到算子周期。

有 warmup、多个 kernel、重复 launch 时逐任务隔离后再汇总。不同 bin 加载区间可用于区分并与 taskId 对照；同一 bin 多次 launch 不能仅凭 PC 区分，需明确任务边界。没有边界就标注“整段记录，含哪些任务”，不冒充单算子性能。

核频率已核实且以 GHz 表示时：

```text
估计执行时间(ns) = cycle / frequency_ghz
估计执行时间(us) = cycle / frequency_ghz / 1000
```

这是**按模型配置估计的设备执行时间**，不是实际芯片测量，也不是“宿主还要跑多久”的 ETA。宿主墙钟（初始化、编译、仿真、回读、析构）单列，不替代 cycle；没有可靠推进率就不猜剩余运行时间。多个 kernel 各自列出；没有串并行时序证据，不将各自时间相加冒充端到端延迟。

## 4. 每次运行后的默认交付

原数值比较和退出/收尾检查保持不变，额外固定输出以下信息（成功和失败都输出）：

| 项目 | 本轮值 |
|---|---|
| 运行入口 | npusim 程序运行路径、直接 CAModel 或 sim 文件加载路径，实际启动命令 |
| 数值/执行/退出判定 | 各自填写，不用 exit 0 代替数值 PASS |
| 模型、模式与实际配置 | 模型身份、配置路径/SHA、有效主机线程、AIC/AIV 核频率及来源 |
| 目标身份和范围 | kernel/task/launch、核范围、已完成 block，是否包含 warmup |
| cycle | SDK 指令周期；有任务周期时另外列出 |
| 估计执行时间 | 按已核实频率换算的 ns/us，注明是模型估计 |
| 宿主墙钟 | 单列，仅表示运行成本 |
| 证据与缺项 | summary/DB/trace/配置/日志路径，配对限制；失败原因/缺失数据 |

默认汇总不额外请求授权；不因此修改共享模型、补装依赖、重跑原模型、停止长跑或放宽数值容差。只有确需超出已有运行范围时再说明具体阻塞。
