---
name: a6-npusim
description: A6 输入分流：程序默认 npusim，环境缺少时直接 CAModel；cases 走 sim。
---

# A6-npusim 模拟器运行入口

输入 `warmup=auto|on|off`（默认 auto），`purpose=accuracy|performance|both|unspecified`（默认 unspecified），`scope=launch|window|cold`。CCE/native 按目标做[预热预检](references/cce-warmup.md)，先向用户展示冲突和原因。含精度、冷启动或已有有效预热不追加；目的或证据不明先澄清。仅独立性能 launch 可申请注入：auto 等明确同意，on 仍须安全审查与审批，off 保留原逻辑。Triton 和 sim 文件加载不使用 CCE 注入。

按输入选择唯一执行路径；**三种执行方式共用当前包的模型，不重复运行同一个任务**。Triton 是程序输入类别，不是第四种启动方式。

| 输入 | 默认执行子 skill | 配套输入与实际执行链 |
|---|---|---|
| Python 脚本、`python -m pytest`/pytest 用例、Triton 用例、自写 launch kernel 脚本 | [npusim](execution/npusim/SKILL.md) | 原命令/参数、pytest 选择范围、本地依赖、数据与 oracle；npusim → 用户程序 → CANN runtime → CAModel |
| 上述程序输入在所选解释器/环境中确认缺少npusim，或用户明确选择直接方式 | [直接 CAModel](execution/CAModel/SKILL.md) | 已安装的原生解释器、原程序与同包 runtime/driver/模型；用户程序 → CANN runtime → CAModel |
| 完整 cases（原生 case 目录/清单及引用资产） | [sim](execution/sim/SKILL.md) | [公共校验](references/sim-case-json.md) → 配置/即时资源门 → 同包 sim → CAModel |
| 普通 `.o` 加原用例信息，尚不是 case | [sim 的 adapter](execution/sim/adapter/SKILL.md) 准备后回同一 sim | 保留原接口、输入与 oracle；不是新增执行方式，不扩适配能力 |

## 先明确用例类型，再选择执行方式

本入口只识别输入与分流，**不激活环境、不执行环境探测**。按用户说明、原调用、可信配置和只读源码/清单确认用例路径及类型；不把所有 `.py` 当 Triton，不按扩展名执行用例。禁止导入用户用例、真实 pytest collection 或设备初始化来分类。

1. 记录原用例路径、原命令/全部参数、pytest 选择器、cwd、stdin、依赖/数据和 oracle；类型未知、路径含义不清或输入不足时，一次列出已知缺项、用途并询问用户，停在分流前。
2. `A6_INPUT_KIND` 由已确认的输入合同填写：`triton`、`python`（含非Triton pytest）、`native`（非Python原生 launch）、`cases`。`.o` 仍只走现有 sim/adapter 准备，不新增类型或扩能力。
3. 记录执行方式来源 `A6_EXECUTION_SOURCE=explicit|default`：只有用户明确指定才为 `explicit`，未指定为 `default`，不能在子流程中丢失来源。用户指定 npusim/CAModel/sim 时先核支持该输入及原调用；显式方式不兼容或未提供的包装器停止说明并询问，不悄悄改路。
4. 未指定方式的 Python/pytest/Triton/自写launch 程序进入 [npusim子流程](execution/npusim/SKILL.md)，cases 进入 [sim](execution/sim/SKILL.md)。原生launch是否受npusim的 USER_APP 接口支持须先核包说明；不支持则询问，不能伪装为Python。只有 npusim 子流程在所选环境中**确认顶层缺少npusim**且来源为 `default` 才转 [CAModel](execution/CAModel/SKILL.md) 继续收参/检查，不在根运行探测。

依赖损坏、权限/配置错误、资源门拒绝、编译失败或数值失败不允许自动换路。显式 npusim 缺失也必须说明原因并询问；不能把不明故障当缺少模块。cases 校验失败停止，不转 adapter 修补；adapter 的单 AIV/单 block 等限制不上移到原生 case。只有 Python 不假装能回放 bin；缺 STC 不等于 CAModel 不可用。原命令与选择范围不变，不以 vector_add 替代用户输入。

## 启动前共用流程

所选子流程先收齐必需参数并完成环境检查，之后才执行[配置确认](configuration/SKILL.md)：输入归一后环境适配，未指定自动推荐，明确不适配须用户选择；交付同一份本轮最终配置。随后紧贴启动执行[资源检查](resources/SKILL.md)，任务由服务管理时在其执行槽内进行，失败不启动；配置合法、环境适配与当前资源允许启动分别记录，不在主入口重复资源规则。

## 先核对原始日志与结果

三条路径都先执行 [日志与结果判读](references/log-reading.md)：外层 dashboard 只用于观察进度，结果字段从本轮原始日志及二进制/结构化产物读取；不要为展示截断重跑成功模型。原生设备计数的频率未知时仅报 raw counter，不套用核频率。

## 三条路径共同的默认结果

每次运行结束后，三个执行子 skill **都必须执行** [cycle、模型配置与时间汇总](references/cycle-performance.md)，无需另问是否获取性能数据：

1. 输出实际模型身份、运行模式、配置路径/SHA、有效线程数和核频率及来源。
2. 输出逐 kernel/task 的**指令 cycle** 和 `cycle / frequency_ghz / 1000` 换算的**估计执行时间（微秒）**。
3. 有任务完成日志时另列整任务周期；不把 warmup、其它 kernel 或整芯片 cycle 混成单算子指标。
4. 单列数值判定、模型/用户进程退出、宿主耗时和原始证据路径。
5. 失败、未结束、缺 trace 或频率未知时明确列原因，不填虚假零值，不为补报告重跑模型。

优先读取本次已有 SDK summary/DB，必要时复用同包离线 decoder；不另写一套解析/计时口径。估计时间是模型设备时间，不是实际芯片测量，也不是宿主剩余运行时间。

## 统一结果交付（三路共用）

分流时保留原任务目标。完成上述原始证据核对、保全和性能取数后，三路都在**运行进程之外**执行下列离线收尾；启动前被阻断而已有目录时也记录阻断。不得替换原退出码、修改比较器、合并多轮、为补证重跑，或把正在运行当终态。

`DIR` 指本轮冻结证据目录，目录名为 run_id；`ROUTE` 按实际路径取 `npusim`、`CAModel` 或 `sim`。优先用独立空父目录下的同名真实副本，按下文保留相对布局、原始字节和来源，拒绝链接。若根已有用例 `result.json`，**必须用新副本**，将原用例结果及同级 `checks.json`（如有）复制为副本的 `work/result.json`、`work/checks.json`，不得覆盖原件或复用旧统一报告。直接方式有 `cwd.txt` 时按原 cwd 相对布局复制用例结果。没有结构化比较时不补造。

三路保留门禁后采集的 `launch-environment.json`（旧轮不补造）、`configuration/model.json`、最终门禁及原始日志。门禁按本轮启动引用与完成时间核对，只有有序编号时按编号；无法区分新旧则停止核对，不拼接。明确拒绝或等待选择且未启动为阻断，与执行冲突不得通过。先确认目标、同轮来源和原比较合同：FA/GEMM 必须核 `checks.json`、原始 CHECK 和对应 CASE_NUMERIC_PASS；add_one 核 KERNEL_START 和 TRITON_VECTOR_ADD_PASS；不把这些标志套给其他程序。其他数值结果需原生同轮 run_id 和终态内嵌同一比较及通过记录；缺证不补写。

- npusim：保留 `app-exitcode`、`exitcode`、`retention-exitcode`、`retention-check-exitcode`、完整 `preserved/`（收据、三清单、三源副本）、`run.log` 及收据指向的 `profile/<本轮归档>/npusim.log`。复算保全副本；外层不代替内层。
- CAModel：保留 `app-exitcode`、`started-at`、`finished-at`、`app.pid`、`argv.nul`、`cwd.txt`、`model-config.sha256`、`app.stdout`、`app.stderr`；监督器布局用 `launch.json`、`launch-environment.json`、`status.json`、`natural-exit.json`、`exitcode`、原 `<operator>.stdout/.stderr`、`work/`。
- sim：保留 `exitcode`、`started-at` 和 `finished-at`（ISO 8601）或原监督器 `status.json`（exited、returncode、起止秒等），`model.stdout.log`、`model.stderr.log`。退出与任务分验：原 `manifest.json` 的 expected_tasks、配置 SHA 与 `log_ca/*.instr_log.dump` 的各任务 done 块逐一核对；无 oracle 不判数值通过。

上述布局核对加载配置、线程、任务与对应版本收尾；其他格式不能据时间和零退出放行。生成和校验前独立选择可信本机 `A6_REPORT_SDK_ROOT`，保留同轮加载模型路径与 SHA，勿从报告设定；保留原始 instr.bin、核日志及归档 `.soc-version`，按[自动取证边界](references/cycle-performance.md#统一报告的自动取证边界)复算匹配窗口。旧格式整段离线解码结果可原样复制为 `performance.json`，连同 `work/instr.bin` 及对应 `source-manifest-before.json`（若引用），仅匹配窗口记 ticks。当前 `summary.json` 只有摘要自述，不能独立证明 CA 目标 launch、完整配对和实际时钟域；保留原计数并与复算窗口对照，冲突单列；`sdk_estimate` 仅为 SDK 窗口估算，非实测或完整周期。其他布局保留原件，按上文另列可证实指标，不手填字段冒充支持。

```bash
# GOAL 默认 numeric；仅明确只验执行用 execution，明确还要求完整性能用 performance。
python3 -B "$A6_SKILL_DIR/scripts/generate_result.py" --run-dir "$DIR" --route "$ROUTE" --goal "${GOAL:-numeric}" &&
python3 -B "$A6_SKILL_DIR/scripts/validate_result.py" --run-dir "$DIR"
```

交付 `result.json`、中文 `summary.txt`、`report-request.json` 和所引证据。两命令退出 0 只表示生成或校验有效；非零停止交付，核对原件与路径，不覆盖、不重跑。运行看 `status`：`SUCCESS` 要求退出及目标通过，`FAILED` 表示明确失败，`BLOCKED` 是启动前阻断，`INCOMPLETE` 表示目标缺证。默认缺性能不推翻已通过的数值和退出；未测量值为 null。报告核验不替代原始证据真实性、执行子流程或配置生效验收。

## 共用资产与边界

- [环境配置](references/environment.md) 和 `scripts/activate.sh` 仍位于本入口目录，`A6_SKILL_DIR` 始终指向此根目录；三个执行子 skill 共用 `config/`、`assets/`，不复制第二份。
- 每轮独立目录和缓存，冻结原始输入/配置/二进制；不修改 SDK、原算法或原比较规则。
- 任务由既有任务服务/监督器管理时，沿其队列、机器执行锁和登记状态运行；本机独立运行直接使用本机配置与容量，服务API、机器登记或槽位不是通用前提。不因选择另一入口启动第二个模型或停止已有长跑。
- 数值通过、目标指令命中、性能取数和自然退出分别验收。某条入口未实跑时不称该入口已通过。

## 维护与准入

修改共享内容前必须读取 [Skill变更审核规范v2原文](references/skill-admission.md)。按 M1–M10 检查完整候选包与完整执行路径，不只看patch；保留领域职责、有效义务、授权边界和决策前的可达性。嵌套skill各自独立准入，候选仅含本skill自有文件；改动影响对端输入/输出/授权/验收时提供 `handoff_clauses`，只核交接条款，不重新审核对端实现。

准入判定只按v2的五分项 JSON：scope_fit、evidence_support、useful_change、proportionality、contract_preservation；每项有passed、独立reason及methods，reason须按规范提供本轮输入的连续原文引文和位置。accepted严格等于五个passed的逻辑与，硬性缺陷不能被收益抵消；完整输出字段和引文要求以原文为准。

这是实验规范快照，**没有自动安装hook、CI或评审后端，也不替换正式准入配置**。准入通过不证明模型实跑或性能改善，不替代运行结果报告。公开使用前仍须核对源码、数据与依赖授权；来源哈希不等于许可。使用前提与验证范围见 [README](README.md)，性能改进建议保留在 [待处理议题](references/issues/0001%20%E6%98%8E%E7%A1%AEcycle%E7%BB%9F%E8%AE%A1%E8%8C%83%E5%9B%B4%E4%B8%8E%E8%80%97%E6%97%B6%E6%8D%A2%E7%AE%97%E6%9D%A1%E4%BB%B6.md)，不得当作已实现功能。
