---
name: a6-resources
description: Use before starting A6 models on Linux or WSL.
---

# 启动前资源检查

用于每次新增模型启动；在[配置确认](../configuration/SKILL.md)完成后执行。只采样/判定，不安装调度器、持续监控、自动等待、杀进程或修改服务准入。配置合法、环境适配不证明当前能启动。

## 1. 定位实际执行范围与准入策略

1. 仅当本任务由现有任务服务/监督器管理时，才核对其机器注册/准入状态、执行槽与在跑任务；其禁止接单或登记漂移时暂停，不为跑用例开准入或修服务。本机独立运行不查询服务API、不要求机器登记或槽位，直接使用本机配置与本机容量。
2. 优先使用当前执行环境/服务的**明确准入策略**，记录策略来源及其对CPU、内存、宿主和任务预算的覆盖。不能以自带缺省门绕过更严格的现有策略。
3. 没有现成策略时，用下面保守门。它是本skill的启动策略，不是用户给定硬限、硬件极限或历史性能结论。需要不同策略时由环境维护者明确，不因用户选择推荐线程临时降低标准。
4. 有效CPU必须是实际进程范围；任务内存预算须覆盖新模型及其子进程的峰值估计（来源/未知分列）。WSL读取guest和Windows宿主两侧，任一关键数据缺失即暂不启动。

## 2. 缺省门：硬容量不可选，当前负载由本轮用户选择

每次从脚本所属 skill 的 [config/resources.json](../config/resources.json) 加载策略，与 cwd 无关；明确指定 `--config PATH` 时读该完整文件。仅接受所示键，百分比为 (0,100]、GiB 为正数，可用小数；小数或指数形式须能经浮点读入、JSON 写出后保留原十进制数值，否则拒绝，不按舍入值准入。`memory.reserve_percent`、`memory.reserve_gib` 可单项设为 `null` 禁用，双 null、缺失、重复、多余键、布尔、字符串、非有限值或不可读均拒绝，不回退。收据 `policy_path` 和 `policy` 记录来源和生效值，加载失败时策略为 null 并给出原因。

本门分两段。**硬条件**（容量、内存、未知预算、数据/范围）任何用户选择都不能放行，仍为`exit 2`；**软条件**（当前CPU忙、空闲余量不足）只表示本次需要用户决定线程，为`exit 3`，停在启动之前询问，不静默裁剪、不自动采用推荐值。

| 硬条件：拒绝，用户选择也不能放行 | 拒绝条件 |
|---|---|
| CPU容量 | 本轮最终线程数超过**已核实的有效CPU容量**。容量取guest有效CPU与WSL宿主各样本逻辑CPU的**较小者**；guest/host/模型线程数不必相等，只需不超过该容量 |
| 可用内存 | guest 和 WSL host 各自任一样本 `available_bytes - task_memory_bytes < max(total_bytes × reserve_percent / 100, reserve_gib × 2^30)` 即拒绝；默认取总量 10% 与 4 GiB 的较大者，等于通过；仅首次未知预算探针按零扣减，仍查预留 |
| 未知任务内存 | 普通任务拒绝；只有明确`first-small-probe`可走首次小用例、单任务、不扩批、不并发分支，明确不保证内存安全 |
| 数据/范围 | 缺失、不合法、无法读取、非有限/布尔/零值、样本间容量不一致、作用范围不明或WSL宿主不可达时拒绝，不当作空闲，也不给出推荐值 |

| 软条件：只触发本轮选择，不拒绝容量内配置 | 警告条件 |
|---|---|
| CPU采样 | 连续3个1秒采样窗口，任一CPU busy >= `cpu.warn_usage_percent`（默认 80%） |
| 新增线程需求 | 本轮最终线程数超过任一样本的`有效CPU × (1-busy/100)`；WSL宿主也用宿主CPU数核对 |

推荐线程数由本次样本算出：取两侧各窗口`有效CPU × (1-busy/100)`的最小值向下取整，再限制到不超过本轮线程数和容量，最少1。推荐只会减小线程，不会增大现有线程，也不会给0；零空闲时1只是最小合法建议，**不保证空闲或性能**。`recommended_threads`和`cpu_capacity`在容量/数据不可信时为null。

把每个新增线程保守计为一个忙CPU是容量预留近似，不是实测利用率或持续保证；瞬时采样会过期。busy未达警告阈值也可能没有空间承受新线程。即使预算已知，本门也不承诺未来负载和实际内存不变。

Linux使用`/proc/stat`计数差及`MemAvailable`，不把`MemFree`当可用内存；不重复计入guest/guest_nice，缺省门保守把iowait算压力。WSL宿主用只读WMI raw CPU差值和可用物理内存，不改`.wslconfig`、内存回收策略或服务。

[helper](../scripts/check_resources.py)仅支持Linux/WSL整机/整guest采样；启动时核对affinity与有效CPU未变。受限affinity、cgroup v1/hybrid、有限CPU quota/memory.max/memory.high或无法解析namespace时fail closed，转交已有服务的scope-aware采样/准入，**不要删检查或传宿主CPU总数绕过**。这不是自动支持所有容器的通用资源框架。

### 本轮 CPU 选择（exit 3）

CPU 繁忙触发选择时，向用户给二选一：**接受本次推荐**（`recommended_threads`）还是**保持原值**（`A6_FINAL_THREADS`）。两个选择都仍须满足硬容量；有硬错误时即使带选择也是`exit 2`。用户确认的原值不再被同类 CPU 忙条件挡住。选择只对本轮有效：`--cpu-load-choice recommended|original`表示已取得本轮答复，不是通用force，没有真实答复不得填，也没有默认值。选择后helper仍重新采样并重新检查全部硬限制，不复用旧`allowed`；用户选的具体合法线程数就是本轮线程数，不强制它等于新采样的新建议而反复追问。选择不放宽内存、范围或容量。

[配置确认](../configuration/SKILL.md)按保留比例算出的线程预算只是**默认推荐**，不是硬件容量上限；合法的显式线程数超过该推荐但不超过已核实容量时属于用户选择，不称“硬件不适配”，也不因此硬拒绝。

## 3. 准备参数，但不提前消费旧快照

在已完成配置的同一bash脚本中，用`terminal`准备以下参数。先根据任务证据明确设置`A6_RESOURCE_MODE=known-budget`或`first-small-probe`；**没有默认probe**。第一种还须设置`A6_TASK_MEMORY_BYTES`为有来源的正整数预算，第二种先确认确为首次合法小用例，将未知预算和限并发写入运行记录。

```bash
: "${A6_SKILL_DIR:?指定skill根目录}" "${A6_RUN:?指定本轮运行目录}"
: "${MODEL_CONFIG:?先完成配置确认}" "${A6_FINAL_THREADS:?指定最终线程}"
: "${A6_EFFECTIVE_CPUS:?核对本轮有效CPU}" "${A6_RESOURCE_MODE:?选择预算或首次小用例}"
A6_RESOURCE_ARGS=()
case "$A6_RESOURCE_MODE" in
  known-budget)
    : "${A6_TASK_MEMORY_BYTES:?提供有来源的任务内存预算}"
    A6_RESOURCE_ARGS+=(--task-memory-bytes "$A6_TASK_MEMORY_BYTES") ;;
  first-small-probe) A6_RESOURCE_ARGS+=(--probe) ;;
  *) printf '未知资源模式，拒绝启动\n' >&2; exit 1 ;;
esac
# helper自动识别WSL；已知是WSL但检测信号被包装器隐藏时显式补 --wsl。
# A6_CPU_LOAD_CHOICE 不在此设置：只有用户对本轮 exit 3 答复后，才在重跑时给出
# recommended 或 original；未答复时保持未设置（空）。
```

## 4. 紧贴模型启动采样（服务管理时在其槽内）

**先确认本任务是否由既有服务管理：是则先取得其执行槽；否则直接在本机运行目录采样。随后运行资源helper，成功后立即走原启动命令。** 不能把排队前快照当许可；中途等待、换环境、配置变动后重做适配与采样。配置路径/SHA/最终线程同本轮配置收据核对，禁止资源门使用旧线程预算。

**WSL 后台采样的保守建议**：仅当 Windows 从 `wsl.exe` 发起任务，且后台 worker 仍依赖该会话跨系统调用 PowerShell 时，即使用了 `setsid` 或 `nohup`，也建议让原调用方等到即时采样完成并确认真实派发，或拒绝、等待选择、采样失败已落盘并结束。不据此要求独立互操作通道或其他启动方式保持原会话。

对照 Windows 端 `wsl.exe` 返回时间与同一轮采样收据的起止时间、宿主样本和退出码，再查执行器日志中实际应用的启动记录；只有后台 PID 不算派发。本机对照中提前返回曾遇到 30 秒超时，保持会话时另三次均取得 3 个样本，不能据此推定所有超时的原因。超时表示宿主数据未知，不是内存拒绝；后者须有有效样本证明扣除预算后低于预留。两者均停止，不绕过宿主检查、不改时限、不复用样本；获准重试后重新采样。

三入口都执行下面同一段门。每次调用按UTC时间戳生成新收据名（`$A6_RUN/resources-<时间>.json`），不覆盖先前准入记录；exit 3 后用户答复重跑会写新收据而不是复用旧的。退出码`0`允许启动；`3`等待用户选择CPU线程，**必须停在启动之前**问用户，不得当作模型失败、吞成`exit 1`或预填选择；`2`硬拒绝或采样失败，同样不得启动。用户答复后带`--cpu-load-choice`重跑，仍从新样本开始。

```bash
# CPU load gate begin
# exit 0=可启动；3=等待用户选择CPU线程，必须停在启动前询问；2=硬拒绝/采样失败。
# 不预填选择：A6_CPU_LOAD_CHOICE 只在用户对本轮 exit 3 作出真实答复后设置。
A6_CPU_CHOICE_ARGS=()
if [ -n "${A6_CPU_LOAD_CHOICE:-}" ]; then
  case "$A6_CPU_LOAD_CHOICE" in
    recommended|original) A6_CPU_CHOICE_ARGS=(--cpu-load-choice "$A6_CPU_LOAD_CHOICE") ;;
    *) printf '未知的CPU负载选择，停止启动\n' >&2; exit 2 ;;
  esac
fi
A6_GATE_RECEIPT="$A6_RUN/resources-$(date -u +%Y%m%dT%H%M%S%NZ).json"
A6_GATE_RC=0
python -B "$A6_SKILL_DIR/scripts/check_resources.py" \
    --output "$A6_GATE_RECEIPT" --threads "$A6_FINAL_THREADS" \
    --effective-cpus "$A6_EFFECTIVE_CPUS" \
    ${A6_RESOURCE_ARGS[@]+"${A6_RESOURCE_ARGS[@]}"} \
    ${A6_CPU_CHOICE_ARGS[@]+"${A6_CPU_CHOICE_ARGS[@]}"} || A6_GATE_RC=$?
if [ "$A6_GATE_RC" -eq 3 ]; then
  printf '本次 CPU 负载偏高：请告知用户选择接受本次推荐线程，还是保持原配置线程；收到答复后附 --cpu-load-choice 重新采样，尚未启动。\n' >&2
  exit 3
elif [ "$A6_GATE_RC" -ne 0 ]; then
  printf '资源门未通过（exit %s）：停止，不得启动模型。\n' "$A6_GATE_RC" >&2
  exit "$A6_GATE_RC"
fi
# CPU load gate end
# 仅在这一检查返回0后，紧接原入口的模型启动命令。
```

未通过时输出`status=rejected`/`status=needs_cpu_choice`、`allowed=false`、原始样本、策略、最终线程、预算和原因；`exit 3`时输出`status=needs_cpu_choice`、`cpu_warnings`、`recommended_threads`、`cpu_capacity`并保留全部原始样本。选推荐值时按其线程在**新的独立配置目录**生成配置，并保留初次建议值与用户答复来源；原配置目录和原收据不覆盖，helper本身不改配置。保留执行槽（如适用）/attempt收据。服务自己释放当前槽，不能改已有任务。给用户“资源恢复后重新提交并重新采样”这一有限重试方式，不自动无限等、自动重试、改小明确参数后偷跑或以“坚持启动”绕过门禁。模型根本未启动时，状态写未启动，数值/性能不填零。

## 验证与局限

资源收据记录UTC开始/结束、3个样本、WSL宿主样本、策略与拒绝原因。helper返回0仅表示当刻缺省门通过，不取得锁、不保证环境合法、不代替服务准入；任何非0都不得执行下一条模型命令。现有服务策略分支同样保留等价收据和失败短路，不建立第二个队列。

[Linux proc文档](https://www.kernel.org/doc/html/v6.7/filesystems/proc.html)、[WMI计数示例](https://learn.microsoft.com/en-us/windows/win32/wmisdk/wmi-tasks--performance-monitoring)、[WSL资源配置](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)用于核对字段/作用范围，不据此自动修改机器。宿主互操作禁用或WMI超时只能暂停/交既有宿主探针，不能用guest空闲替代宿主数据。
