---
name: a6-camodel-replay
description: 经 CANN 包内 sim 加载任务与 bin，并输出周期和估计耗时。
---

# sim 文件加载路径

这是 `npusim/cannsim → 用户程序 → 模型` 之外的另一个入口，不替代前者，也不另建模拟器。两种入口运行后都执行 [同一份性能汇总](../references/cycle-performance.md)：读取本次 SDK summary/DB，必要时离线解码原 trace，再用有效模型频率换算时间。

## 何时选这条入口

- 已有匹配当前模型的 bin、任务/队列/拓扑描述和数据，用户选择直接回放模型。
- 只有普通 `.o` 和原用例接口/输入时，先按 [原生 case JSON 规则与离线适配](../references/camodel-case-json.md) 准备新case：可重定位ELF先用原工具链链接，支持的静态镜像由helper适配；不从`.o`猜数据或oracle。完成后继续下列同一配置、资源、执行和结果流程。
- 只有 Triton Python、依赖 torch_npu 运行时生成参数和调度时，优先走 [npusim/cannsim 程序运行路径](../triton/SKILL.md) 的 npusim/cannsim 入口；不能把 Python 文件或 raw bin 直接作为 `sim` 参数。
- 原脚本调用 `stc/devmem` 或设备接口，不等于独立 CAMODEL 启动器；缺 STC 仅阻断那个入口，不自动证明模型不能运行。

## 1. 发现模型和输入合同

从用户指定 CANN 包查 `tools/simulator/<实际芯片>/camodel` 或当前包真实对应目录，确认 `sim`、模型 `.so`、模型配置及其依赖。先核帮助、现有脚本和实际加载器，不跨包猜芯片标识，不借另一版模型替代被测模型。

在已核实的 dav_9201 STARS 回放入口中：`sim` 从 cwd 的 `case/top.json` 加载 chip/die，再由 `case_path`、`sq_file` 定位队列和任务描述，最终加载 bin、参数和数据；**不是** `sim input.bin`。这是该加载器的合同，其他版本必须重新确认。

优先检查仓库原始资产目录及既有完整配置，而不是只看转换后的 STC 脚本。已有 TOML/旧拓扑文本时，只做已核实的格式转换，保留字段类型、地址、栈、分组、核池、队列顺序与输入数据；不自己猜地址、不按文件名推定配置格式、不为跑通补随机或零输入。

## 2. 在全新目录准备副本

目录结构应满足当前加载器，例如：

```text
<run>/
  sim                         # 同一 CANN 模型的可执行文件，或指向它的链接
  *.so                        # 同包原库，或指向它们的链接
  parameter*/、etc/、*.cfg     # 当前模型实际需要的成套配置副本
  <model-config>.json         # 当前模型真正读取的配置副本
  case/top.json
  case/payload/               # 原 bin、数据、队列和任务描述副本
  run.sh、原始日志、退出记录
```

仓库 `assets/tests/sim/` 下保存了一份已按此相对布局整理的原生 case 示例（warmup AIC 后 broadcast AIV，各 64 blocks），其 `case/` 可直接复制到本轮目录：只补 `sim`、模型库和该包配置，不另造启动器，字段与地址不改。示例本身没有数值 oracle，判定范围见其 README。

冻结源文件和副本的SHA。按[配置确认](../configuration/SKILL.md)完成输入归一、环境适配，交付同一合同的独立`MODEL_CONFIG`、最终线程和来源收据；按[资源检查](../resources/SKILL.md)准备预算参数。只改确认项并读回override日志；主机线程数、AI core数、AIC/AIV核频率分别记录。不改SDK、原bin、用户原配置或原用例预期。

## 3. 执行该包的 sim

下面是已核实dav_9201/Ascend960DT_968B7加载方式的可配置命令骨架。先设`A6_SKILL_DIR`为skill根目录、`CANN_ROOT`为所选包，`A6_RUN`为本轮绝对路径；前两步与两个子skill的准备片段在同一bash完成，传入最终配置与资源参数。其他目标不能照抄示例硬件值；命令不凭空创建任务。仅限已核实支持`CAMODEL_CONFIG_PATH`的消费者。

```bash
# 任务由原任务服务/监督器管理时，经其取得同一机器执行槽；本机独立运行时直接执行。
# 不将此脚本再次包在 npusim record 内，也不在 SDK 安装目录直接运行。
: "${A6_SKILL_DIR:?指定skill根目录}" "${CANN_ROOT:?指定CANN包}" "${A6_RUN:?本轮目录}"
: "${A6_FINAL_THREADS:?最终线程}" "${A6_EFFECTIVE_CPUS:?有效CPU}"
: "${A6_RESOURCE_MODE:?资源预算模式}"
declare -p A6_RESOURCE_ARGS >/dev/null 2>&1 || exit 1
source "$CANN_ROOT/set_env.sh" || exit 1
cd "$A6_RUN" || exit 1
: "${MODEL_CONFIG:?指定本轮实际模型配置文件}"
test -x ./sim && test -f ./case/top.json && test -f "$MODEL_CONFIG" || exit 1
ulimit -n 65536
ulimit -c 0
export NPU_USE_MODEL=1
export ESL_HARDWARE_VERSION=0x1000
export ESL_SOC_VERSION=Ascend960DT_968B7
export CAMODEL_CALL_TYPE=1
export CAMODEL_CONFIG_PATH="$MODEL_CONFIG"
export LD_LIBRARY_PATH="./:${LD_LIBRARY_PATH:-}"
python -B "$A6_SKILL_DIR/scripts/check_resources.py" \
    --output "$A6_RUN/resources.json" --threads "$A6_FINAL_THREADS" \
    --effective-cpus "$A6_EFFECTIVE_CPUS" "${A6_RESOURCE_ARGS[@]}" || exit 1
exec ./sim
```

`CAMODEL_CALL_TYPE=1` 选择上述已确认的任务加载路径；不是所有模型版本的通用常量。由外层服务/监督器执行时应从一开始保存 stdout/stderr、开始/结束时间、模型返回码和锁收据，并沿用其串行队列/机器锁；本机独立运行时至少自行保存同等记录。不为 sim 文件加载路径再造执行器或第二套调度。

保持与主入口相同的运行约束：不自动超时、停进程或重试；工具连接中断不等于模型退出。确认同一 attempt 的状态再接续，不重复启动。用户仅授权 npusim 运行时，不因这条入口存在就自行切换。

## 4. 结束后执行共同取数流程

先按 [日志与结果判读](../references/log-reading.md) 核对原始输出、二进制/结构化结果及退出收据。直接 sim 读取本轮 stdout/stderr，不套用 npusim 的内层目录；若外包服务展示有裁剪，仍回到实际产物核验。

1. 核对模型返回码及 join/destruct/stop 等当前版本完成标记、原数值比较、预期 task/block 完成情况；这些判定分列。纯回放没有原数值 oracle 时明确“数值未验证”。
2. 保存本轮实际模型配置路径/SHA、有效线程数和 AIC/AIV 频率，以及原始 `instr.bin`/日志。尚在运行时只报推进证据，不把前缀当完整性能。
3. 将已完成的记录交同包 SDK 报告器/decoder，按 [共同 cycle 流程](../references/cycle-performance.md) 识别记录格式、核编号和 task/launch 边界，读取 `exec_time_ticks`，换算 `cycle / frequency_ghz / 1000` 微秒。
4. 有 `done.start/tick` 记录时另列整任务跨度；控制台整芯片 cycle 只作对应范围的旁证，不当单 kernel latency。

默认结果表必须注明 `入口=sim 文件加载`；npusim/cannsim 路径则写对应入口。**同一套 cycle 单位、频率核对、任务隔离与时间公式适用于两条入口，不是 broadcast 专用方法。** 公用的是取数/换算合同，不是假设所有版本都产相同文件或可直接比较两次配置不同的运行。
