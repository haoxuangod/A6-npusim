---
name: a6-camodel-replay
description: 直接运行 CANN 包内 CAMODEL 并输出周期和估计耗时。
---

# 直接运行 CANN 包内 CAMODEL（第二运行入口）

这是 `npusim/cannsim → 用户程序 → 模型` 之外的另一个入口，不替代前者，也不另建模拟器。两种入口运行后都执行 [同一份性能汇总](../references/cycle-performance.md)：读取本次 SDK summary/DB，必要时离线解码原 trace，再用有效模型频率换算时间。

## 何时选这条入口

- 已有匹配当前模型的 bin、任务/队列/拓扑描述和数据，用户选择直接回放模型。
- 只有 Triton Python、依赖 torch_npu 运行时生成参数和调度时，优先走 [Triton 子 skill](../triton/SKILL.md) 的 npusim/cannsim 入口；不能把 Python 文件或 raw bin 直接作为 `sim` 参数。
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

冻结源文件和副本的 SHA。私有模型配置只改已授权项，例如消费者支持的 `sysconf.esl_top_thread_cnt`，并读回 override 日志；主机线程数、AI core 数、AIC/AIV 核频率分别记录。不改 SDK、原 bin 或原用例预期。

## 3. 执行该包的 sim

下面是已核实 dav_9201/Ascend960DT_968B7 加载方式的可配置命令骨架。`CANN_ROOT`、`A6_RUN` 和 `MODEL_CONFIG` 必须先指向正确的现有路径；其他目标不能照抄示例硬件值。运行目录和任务资产按前两步已准备好，命令本身不负责凭空创建任务。

```bash
# 经原任务服务或现有监督器执行此脚本，先取得同一机器执行槽。
# 不将此脚本再次包在 npusim record 内，也不在 SDK 安装目录直接运行。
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
exec ./sim
```

`CAMODEL_CALL_TYPE=1` 选择上述已确认的任务加载路径；不是所有模型版本的通用常量。外层监督器应从一开始就保存 stdout/stderr、开始/结束时间、模型返回码和锁收据；沿用已有服务的串行队列/机器锁，不为直跑再造执行器或第二套调度。

保持与主入口相同的运行约束：不自动超时、停进程或重试；工具连接中断不等于模型退出。确认同一 attempt 的状态再接续，不重复启动。用户仅授权 npusim 运行时，不因这条入口存在就自行切换。

## 4. 结束后执行共同取数流程

先按 [日志与结果判读](../references/log-reading.md) 核对原始输出、二进制/结构化结果及退出收据。直接 sim 读取本轮 stdout/stderr，不套用 npusim 的内层目录；若外包服务展示有裁剪，仍回到实际产物核验。

1. 核对模型返回码及 join/destruct/stop 等当前版本完成标记、原数值比较、预期 task/block 完成情况；这些判定分列。纯回放没有原数值 oracle 时明确“数值未验证”。
2. 保存本轮实际模型配置路径/SHA、有效线程数和 AIC/AIV 频率，以及原始 `instr.bin`/日志。尚在运行时只报推进证据，不把前缀当完整性能。
3. 将已完成的记录交同包 SDK 报告器/decoder，按 [共同 cycle 流程](../references/cycle-performance.md) 识别记录格式、核编号和 task/launch 边界，读取 `exec_time_ticks`，换算 `cycle / frequency_ghz / 1000` 微秒。
4. 有 `done.start/tick` 记录时另列整任务跨度；控制台整芯片 cycle 只作对应范围的旁证，不当单 kernel latency。

默认结果表必须注明 `入口=direct CAMODEL`；npusim/cannsim 路径则写对应入口。**同一套 cycle 单位、频率核对、任务隔离与时间公式适用于两条入口，不是 broadcast 专用方法。** 公用的是取数/换算合同，不是假设所有版本都产相同文件或可直接比较两次配置不同的运行。
