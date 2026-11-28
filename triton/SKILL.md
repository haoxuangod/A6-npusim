---
name: a6-triton-operators
description: 经 npusim/cannsim 运行 Triton 算子并输出周期和估计耗时。
---

# Triton 算子路径：npusim/cannsim

先按实际安装选择 `npusim.main` 或 `cannsim.main`；下文代码用 `A6_SIM_MODULE` 表示已核实的入口。共用环境、脚本和资产仍在父级 skill 根目录，`A6_SKILL_DIR` 不变。

## 运行关系

```text
Triton Python kernel
  → Triton Ascend 后端 → bishengir-compile → hivmc-a5 / bisheng
  → 设备二进制
  → torch_npu / Triton launcher → CANN runtime → CA Model 执行
```

`npusim/cannsim` 是 CANN 的 Python 工具，负责选择模型目录、设置子进程加载路径、准备运行目录、启动程序及归档日志。**真正模拟硬件执行的是 CA Model**。CANN 已包含一套模型时直接使用，不需要另建独立 CA Model 运行环境。

独立下载的 ESLMODEL 包提供另一版本的模型库及配置，不包含完整的 Python、Triton 和编译工具链。只有用户要求更新模型时才进行替换；运行已有模型不需要重新安装这些包。

## 1. 选择环境与用例

先读取 [环境配置](../references/environment.md)，选择已验证的编译器组合和上下文复用处理。其他机器按实际安装路径调整，不假设本地目录和兼容型号通用。

优先直接调用原始 kernel。记录源码版本、dtype、shape、grid、编译参数及参考公式。缩小 shape 时保留整除、分块、分组、布局、mask、dtype 配对等算子约束；不要用非法输入制造后端失败，也不要为了通过而静默改计算语义。CPU 参考计算使用 CPU 张量。

## 2. 运行

以下命令在 Linux 的独立 bash 中执行。`A6_TOOLCHAIN` 是完整安装目录，其 `bin/` 与 `lib/meta_op.*.bc` 应成套使用。

```bash
# 首次使用：复制 config/environment.example.sh 为 environment.local.sh，填写路径。
# 选择 skill 的实际安装路径；加载器会自动设置 A6_SKILL_DIR。
source /path/to/A6-npusim/scripts/activate.sh /path/to/environment.local.sh || exit 1
# 按实际安装选择 npusim.main 或 cannsim.main，不按版本名猜测。
A6_SIM_MODULE=npusim.main
python -m "$A6_SIM_MODULE" record --help >/dev/null || exit 1
ulimit -n 65536
ulimit -c 0

mkdir -p "$A6_RUN_ROOT"
A6_RUN=$(mktemp -d "$A6_RUN_ROOT/skill_XXXXXXXX")
printf '本轮运行目录：%s\n' "$A6_RUN"
export TRITON_CACHE_DIR="$A6_RUN/triton-cache"
cd "$A6_RUN"
# 继续前，按本包实际消费者核对模型目录与配置读取位置。
# 若需要 cwd 配置，在独立运行目录准备；若读取模型目录，不能假定 cwd 副本生效。
```

CANN 环境脚本、模型选择逻辑和配置搜索方式随包而异。检查实际入口源码、帮助和启动日志：有的包通过 `ASCEND_TOOLKIT_HOME` 与 SoC 映射选择模型目录，有的接入需要 `CA_MODEL_PATH` 或额外模型环境脚本。不能把 `npusim/core/record/paths.py` 的某种实现推广到所有版本，也不能一律断言工作目录配置被忽略。需要额外脚本时用 `A6_MODEL_ENV_SCRIPT` 指定；最终以用户进程映射和实际配置加载日志验证。Python 环境须包含匹配的 torch、torch_npu 和 Triton Ascend 后端。

任何配置调整都先核对消费者，优先使用支持的独立配置或独立安装副本。不得修改其他任务使用中的安装；确需修改共享配置时先取得授权、等待使用者结束、备份并安排恢复。仅复制配置或设置环境变量不证明消费者会读取它。

先检查测试入口的 imports 和环境变量读取，准备它依赖的模块、输入及变量（不能假定只有 `PROBE_NPU_UTILS`）。复制用户用例及所需模块/输入到运行目录，或保留正确的模块搜索路径；本地文件名有助于规避旧版 cannsim 命令路径解析差异。首次连通性验证可用附带的 [vector_add.py](../assets/vector_add.py)：

```bash
cp "$A6_SKILL_DIR/assets/vector_add.py" ./user_app.py
# 配置中的 A6_NPU_UTILS_SO 非空时，加载器已设置 PROBE_NPU_UTILS。

status=0
python -u -m "$A6_SIM_MODULE" record "python -u user_app.py" \
    -s "$A6_SIM_SOC" -o "$A6_RUN/profile" > "$A6_RUN/run.log" 2>&1 || status=$?
printf '%s\n' "$status" > "$A6_RUN/exitcode"
# 默认：按 references/cycle-performance.md 做运行后轻量汇总，保留原 status。
# 输出模型实际配置、各 kernel cycle、按频率换算的模拟时间；缺项明确报原因。
```

示例执行 256 个 FP32 元素加一，与 CPU 逐元素精确比较，写出 `result.json` 和 `process-maps.txt`。其中 `checks=1` 表示对整个输出张量进行一次精度比较，`elements=256` 是比较的元素数。其他用例按实际比较项目记录，不能照抄固定计数。`PROBE_NPU_UTILS` 只有用例显式读取并注入时才生效，不是 cannsim 或 Triton 的标准开关。

小 shape 也可能耗费较多宿主时间；初始化、执行和收尾时间不是 kernel 性能。命令将日志写入本轮 `run.log`，可在另一个终端用 `tail -f` 观察。若版本支持 heartbeat/phase，可结合 CPU/内存、task 完成、指令进度及数值输出判断；心跳存在本身不证明 kernel 持续推进，不假定固定心跳周期。

命令字符串可带入口参数，例如 `record "python -u user_app.py 3"`。pytest 用例可改为 `python -m pytest -q test_case.py::test_name`。先跑一个合法的小 shape，再按任务扩大覆盖，不直接启动大量参数组合。

### Cube/Vector 用例：FA 与分组 GEMM

[assets/tests](../assets/tests) 中另有 FA 前向/反向和分组 GEMM。kernel 文件保留在 `sources/`，FA 小尺寸输入及 golden 随用例携带；入口分别为 `run_fa.py`、`run_gemm.py`。运行方法、shape、比较规则与来源见 [CV 用例说明](../references/cv-cases.md)。

验证完整 skill 时分别运行 `assets/vector_add.py`、FA、GEMM，每个用独立进程、工作目录和缓存。以实际编译元数据中的 `mix_mode` 判断是否生成 Cube/Vector 混合产物，不能只因测试名叫 FA/GEMM 就断言已覆盖两种执行单元。

### 常用选项

- `record "命令"`：执行并记录。`-s "$A6_SIM_SOC"` 选择当前 CANN 支持的 CLI 型号；例如某些 A6 包使用 Ascend960 映射 dav_9201。不要直接填独立 ESLMODEL 包名。
- `-o 路径`：归档输出根目录；其中可能使用 `npusim_*` 或 `cannsim_*` 命名，以本轮实际输出为准。
- `-g`：执行后生成完整报告；不是轻量性能汇总的前提，每轮仍默认读取已有 cycle 和有效模型配置。
- `-n`：AI core 日志选择，如 `all`、`0`、`0-2,5`，不是主机线程数或 kernel 的 grid。
- `report -e 归档目录 -o 报告目录`：根据已有日志生成报告，无需重跑算子。

具体版本的选项以 `python -m "$A6_SIM_MODULE" record --help` 和 `report --help` 为准。

### 资源与退出异常

- 数值 PASS 后发生 SIGSEGV 仍是退出失败。保留栈和实际库映射，独立检查上下文生命周期；适配库是可选诊断措施，不是所有环境的必需项，也不保证修复所有崩溃。
- 并发前检查可用资源、现有任务和机器执行锁，默认先顺序运行，不套用其他机器的内存或线程预算。
- 退出码 137 在常见 shell 约定下可能表示 SIGKILL，但不能单凭它认定 OOM。结合监督器、内核或 cgroup 记录确认来源；记录缺失时保留未知。该状态不授权终止或清理任何进程，尤其不能仅凭文件名判断进程归属。

## 3. 默认汇总 cycle、模型配置与估计时间

每次运行结束后，无需再次确认，按 [默认性能汇总](../references/cycle-performance.md) 读取本轮 SDK 报告/数据库，输出目标 kernel 的 cycle、实际模型配置及按核频率换算的模拟执行时间。优先读已有产物，必要时仅离线解码；不为补报告重跑模型。失败、未结束或没有可靠时序时也输出状态及具体缺项，不静默填零。

`time_us = cycle / frequency_ghz / 1000`。核频率必须与实际模型配置核对；这是模型估计的设备执行时间，不是宿主剩余运行时间。逐 kernel/task 隔离 warmup，任务跨度、SDK 指令跨度和整芯片 cycle 分列；默认结果表及可直接执行的读取命令见上述说明。

`A6_MODEL_THREADS` 只是期望值，加载器只导出它，不自动写入模型配置。生效值须由当前消费者和日志确认：部分模型从 JSON 的 `sysconf.esl_top_thread_cnt` 取值，并打印 `Using config from SO dir`、`Alias` 或 `Override`；另一些版本读取 CFG 或其他配置。别名日志不证明读取了同名 CFG。先核配置路径、字段和优先级，再在不影响在用安装的前提下调整，最后核对本轮加载记录和有效值；没有消费者证据时报告未知。

## 4. 判定结果

先读 [日志与结果判读](../references/log-reading.md)。外层运行日志中的用户输出可能被 dashboard 截断；按本轮收据选择内层原始归档，不拼接多个 attempt。设备计时须与该轮二进制读值核对，不能拿截断的 `delta` 或 JSON 作判定。

遇到 `vec_err_div_by_zero_t0`、`vec_err_idata_inf_nan_t0` 后模型断言中止时，先读 [浮点异常与中止策略](../references/floating-point-exceptions.md)。无效通道也可能执行浮点异常操作，不能仅因 A5 通过、A6 中止就归因于编译器。可在确认实际配置路径且具备安全隔离/授权后临时关闭异常中止，保持 kernel 和二进制不变复测有效输出，并恢复配置；这不是默认运行设置。

同时核对：编译及 kernel 执行完成、非空数值比较通过、用户进程正常退出。模拟器返回 0 本身不证明算子执行过；配置缺失或提前退出也必须通过实际输出识别。

浮点比较按用例约定容差，整数精确比较；预期有限的输出检查 Inf/NaN。不自动放宽容差。区分编译失败、计算错误、结果正确但退出异常、超时/主动停止、测试输入不合法。数值 PASS 后 SIGSEGV 不算整个运行通过。

保留测试源码和参数、环境/编译器版本、结果与误差、退出码、主日志；需要定位时保留缓存和 IR。证明模型版本要记录实际用户 Python 进程的 `/proc/<pid>/maps`，核对模型 `.so` 的真实路径与 SHA-256；SoC 字符串、目录名和 `CA_MODEL_PATH` 单独都不足以证明。

示例的 `result.json` 只列出路径含 `camodel` 且当前可读取的库；完整映射保存在 `process-maps.txt`。有 `(deleted)`、不可读取映射或库清单为空时，来源验证未完成，不能把清单缺项当作没有异常。

无输出时结合进程 CPU、日志大小/修改时间和 kernel/task 进度判断。先顺序运行，按资源增加并发。日志清理只针对已完成且属于本任务的运行目录，并保留上述证据。
