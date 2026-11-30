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

## 2. 缺省门：当前负载加本轮预算

| 检查 | 拒绝条件 |
|---|---|
| CPU采样 | 连续3个1秒采样窗口，任一CPU busy >=80% |
| 新增线程需求 | 本轮最终线程数超过任一样本的`有效CPU × (1-busy/100)`；WSL宿主也用宿主CPU数核对 |
| 可用内存 | 任一样本可用内存低于总量20%；已知预算时扣除任务预算后仍须保留20% |
| 未知任务内存 | 普通任务拒绝；只有明确`first-small-probe`可走首次小用例、单任务、不扩批、不并发分支，明确不保证内存安全 |
| 数据/范围 | 缺失、不合法、无法读取、作用范围不明或WSL宿主不可达时拒绝，不当作空闲 |

把每个新增线程保守计为一个忙CPU是容量预留近似，不是实测利用率或持续保证；瞬时采样会过期。busy未达80%也可能没有空间承受新线程。即使预算已知，本门也不承诺未来负载和实际内存不变。

Linux使用`/proc/stat`计数差及`MemAvailable`，不把`MemFree`当可用内存；不重复计入guest/guest_nice，缺省门保守把iowait算压力。WSL宿主用只读WMI raw CPU差值和可用物理内存，不改`.wslconfig`、内存回收策略或服务。

[helper](../scripts/check_resources.py)仅支持Linux/WSL整机/整guest采样；启动时核对affinity与有效CPU未变。受限affinity、cgroup v1/hybrid、有限CPU quota/memory.max/memory.high或无法解析namespace时fail closed，转交已有服务的scope-aware采样/准入，**不要删检查或传宿主CPU总数绕过**。这不是自动支持所有容器的通用资源框架。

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
```

## 4. 紧贴模型启动采样（服务管理时在其槽内）

**先确认本任务是否由既有服务管理：是则先取得其执行槽；否则直接在本机运行目录采样。随后运行资源helper，成功后立即走原启动命令。** 不能把排队前快照当许可；中途等待、换环境、配置变动后重做适配与采样。配置路径/SHA/最终线程同本轮配置收据核对，禁止资源门使用旧线程预算。

两入口已给出以下调用与`|| exit 1`短路。每次调用都用新收据名，不覆盖先前准入记录；示例`resources.json`对应一个新attempt：

```bash
python -B "$A6_SKILL_DIR/scripts/check_resources.py" \
    --output "$A6_RUN/resources.json" --threads "$A6_FINAL_THREADS" \
    --effective-cpus "$A6_EFFECTIVE_CPUS" "${A6_RESOURCE_ARGS[@]}" || exit 1
# 仅在这一检查成功后，紧接原入口的模型启动命令。
```

拒绝时输出`allowed=false`、原始样本、策略、最终线程、预算和原因；保留执行槽（如适用）/attempt收据。服务自己释放当前槽，不能改已有任务。给用户“资源恢复后重新提交并重新采样”这一有限重试方式，不自动无限等、自动重试、改小明确参数后偷跑或以“坚持启动”绕过门禁。模型根本未启动时，状态写未启动，数值/性能不填零。

## 验证与局限

资源收据记录UTC开始/结束、3个样本、WSL宿主样本、策略与拒绝原因。helper返回0仅表示当刻缺省门通过，不取得锁、不保证环境合法、不代替服务准入；任何非0都不得执行下一条模型命令。现有服务策略分支同样保留等价收据和失败短路，不建立第二个队列。

[Linux proc文档](https://www.kernel.org/doc/html/v6.7/filesystems/proc.html)、[WMI计数示例](https://learn.microsoft.com/en-us/windows/win32/wmisdk/wmi-tasks--performance-monitoring)、[WSL资源配置](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)用于核对字段/作用范围，不据此自动修改机器。宿主互操作禁用或WMI超时只能暂停/交既有宿主探针，不能用guest空闲替代宿主数据。
