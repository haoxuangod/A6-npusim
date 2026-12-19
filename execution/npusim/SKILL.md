---
name: a6-npusim-execution
description: 经 npusim 运行 Triton 算子并输出周期和估计耗时。
---

# npusim 程序运行路径

输入 `warmup=auto|on|off`（默认 auto），`purpose=accuracy|performance|both|unspecified`（默认 unspecified），`scope=launch|window|cold`。CCE/native 按目标做[预热预检](../../references/cce-warmup.md)，先向用户展示冲突和原因。含精度、冷启动或已有有效预热不追加；目的或证据不明先澄清。仅独立性能 launch 可申请注入：auto 等明确同意，on 仍须安全审查与审批，off 保留原逻辑。Triton 和 sim 文件加载不使用 CCE 注入。

| 输入合同 | 内容 |
|---|---|
| 支持输入 | Python 脚本、`python -m pytest`/pytest 用例、Triton 用例、自写 launch kernel 脚本 |
| 配套输入 | 原命令和参数、pytest 节点/选择范围、cwd、本地依赖与输入、CPU 参考/原 oracle；所选环境的 npusim；只有 Triton 输入需要匹配编译工具链 |
| 不适用输入 | cases 走 [sim](../sim/SKILL.md)；普通 `.o` 加原用例信息走其 adapter；仅默认选择且本子流程确认缺少npusim时进入 [CAModel](../CAModel/SKILL.md) |
| 实际执行链 | npusim record → 原用户程序 → CANN runtime → 同包 CAModel |

本子 skill 只使用已核实的 `npusim.main`，不在这里选择另一包装器或直接启动模型。错误按原路径诊断，不自动换路。共用环境、脚本和资产仍在 A6-npusim 根目录，`A6_SKILL_DIR` 不变。

## 运行关系

```text
Triton Python kernel
  → Triton Ascend 后端 → bishengir-compile → hivmc-a5 / bisheng
  → 设备二进制
  → torch_npu / Triton launcher → CANN runtime → CA Model 执行
```

`npusim` 是 CANN 的 Python 工具，负责选择模型目录、设置子进程加载路径、准备运行目录、启动程序及归档日志。**真正模拟硬件执行的是 CA Model**。CANN 已包含一套模型时直接使用，不需要另建独立 CA Model 运行环境。

独立下载的 ESLMODEL 包提供另一版本的模型库及配置，不包含完整的 Python、Triton 和编译工具链。只有用户要求更新模型时才进行替换；运行已有模型不需要重新安装这些包。

## 1. 选择环境与用例

先收参再检查，最后才进入配置/资源/执行：确认 **CANN包路径及环境脚本、用例路径、原命令/参数/cwd/stdin、类型与执行方式来源**。Python/pytest 须确认实际解释器及原程序依赖；Triton 额外必须给出 `A6_PYTHON_ENV`，非Python launch 只检查其实际启动器/依赖和 npusim 所需的普通 Python，不强制 Triton。

复用已给可信配置中的明确值；一次列出已知缺项及用途并询问用户。补齐前不激活不完整环境、不启动；不暗选另一 CANN/Python，路径歧义仍询问，已明确的信息不重复问。首先只读核用例/数据可读、原可执行入口可执行、CANN脚本归属与支持关系；禁止导入用户用例、真实pytest collection或设备初始化。阅读 [环境配置](../../references/environment.md) 的必需模块检查；下列 source 仅在上述收参完整之后执行。

### 1.1 基础环境与顶层npusim存在性

先只检查/激活选定解释器和CANN（`base` 不要求编译工具或程序模块），再执行此无导入探测。保留根给出的 `A6_EXECUTION_SOURCE`，不可把 explicit 改成 default。

```bash
source /path/to/A6-npusim/scripts/activate.sh /path/to/environment.local.sh base || exit 1
```

```bash
# Program availability probe begin
: "${A6_NATIVE_PYTHON:?指定本次已安装解释器的绝对路径}"
case "${A6_EXECUTION_SOURCE:-}" in
  default|explicit) ;;
  *) printf '缺少或未知执行方式来源，停止并询问用户。\n' >&2; exit 2 ;;
esac
[[ "$A6_NATIVE_PYTHON" == /* ]] || exit 2
A6_PROBE_RC=0
"$A6_NATIVE_PYTHON" -B "$A6_SKILL_DIR/scripts/probe_modules.py" -- npusim || A6_PROBE_RC=$?
case "$A6_PROBE_RC" in
  0) A6_EXECUTION=npusim ;;
  4)
    if [[ "$A6_EXECUTION_SOURCE" == explicit ]]; then
      printf '显式npusim不可用：所选环境缺少npusim，停止并询问用户，不自动换路。\n' >&2
      exit 4
    fi
    A6_EXECUTION=CAModel ;;
  *) printf '环境探测失败，停止；不自动换路。\n' >&2; exit "$A6_PROBE_RC" ;;
esac
# Program availability probe end
```

探测只是静态可发现性证据。spec=None 时由共用探针核搜索根、实际候选及链接目标可访问性，确实不存在的标准库zip占位允许通过；权限/查找器/解释器故障或无法确认的候选停止，不能回退。合法可读符号链接不受禁止。若结果为 CAModel，**到该子流程继续收参和环境检查，不执行本页后续片段**。默认转路不代表CAModel已经可运行；Triton原程序在CAModel仍需其Triton依赖。

### 1.2 所选方式剩余依赖

只有结果仍为 npusim 才执行完整检查：`triton` 必需 torch/torch_npu/Triton Ascend、成套 bishengir-compile/BC、hivmc/bisheng；普通 Python/pytest 只按原imports与调用补齐实际模块（pytest调用必需pytest），native launch 不强制这些模块/工具。按环境文档的 `A6_REQUIRED_MODULES` 片段核所需顶层模块，不以元数据“未找到”作为通过；静态读取npusim包入口、依赖和 USER_APP 解析实现，必要时用逐层 PathFinder 查子模块，不导入父包。确认同包 runtime/driver/模型及配置可读、解析后的真实路径归属、SoC/消费者支持关系；不加载共享库试设备。损坏或无法确认则停止说明缺项并询问，不自动安装或换路。

环境检查完成后才可配置确认。

优先直接调用原始 kernel。记录源码版本、dtype、shape、grid、编译参数及参考公式。缩小 shape 时保留整除、分块、分组、布局、mask、dtype 配对等算子约束；不要用非法输入制造后端失败，也不要为了通过而静默改计算语义。CPU 参考计算使用 CPU 张量。

## 2. 运行

以下命令在 Linux 的独立 bash 中执行。`A6_TOOLCHAIN` 是完整安装目录，其 `bin/` 与 `lib/meta_op.*.bc` 应成套使用。

```bash
# 首次使用：复制 config/environment.example.sh 为 environment.local.sh，填写路径。
# 选择 skill 的实际安装路径；加载器会自动设置 A6_SKILL_DIR。
source /path/to/A6-npusim/scripts/activate.sh /path/to/environment.local.sh || exit 1
# 本子流程已确认npusim存在；full检查按输入类型执行，失败不换路。
[[ "$A6_EXECUTION" == npusim ]] || exit 1
: "${A6_SIM_SOC:?先核本包支持的型号}"
A6_SIM_MODULE=npusim.main
# 只读安装源码/包文档核入口和依赖；不以执行有副作用的--help探测设备。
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

CANN 环境脚本、模型选择逻辑和配置搜索方式随包而异。检查实际入口源码、帮助和启动日志：有的包通过 `ASCEND_TOOLKIT_HOME` 与 SoC 映射选择模型目录，有的接入需要 `CA_MODEL_PATH` 或额外模型环境脚本。不能把 `npusim/core/record/paths.py` 的某种实现推广到所有版本，也不能一律断言工作目录配置被忽略。需要额外脚本时用 `A6_MODEL_ENV_SCRIPT` 指定；最终以用户进程映射和实际配置加载日志验证。Triton 输入的 Python 环境须包含匹配的 torch、torch_npu 和 Triton Ascend 后端；其他程序按实际需要检查。

先检查测试入口的 imports 和环境变量读取，准备它依赖的模块、输入及变量。复制用户用例及所需模块/输入到运行目录，或保留正确的模块搜索路径；核对本包 USER_APP 解析后的入口/cwd/参数及 is_python，不因兼容问题改用其他输入。只有用户选择首次连通性示例时才复制附带的 [vector_add.py](../../assets/vector_add.py)：

```bash
# 仅当本轮输入就是向量连通性示例时使用；其他输入保留原入口及完整本地依赖。
cp "$A6_SKILL_DIR/assets/vector_add.py" ./user_app.py || exit 1
A6_USER_COMMAND='python -u user_app.py'
```

程序输入先按当前包支持的 USER_APP 语法设置 `A6_USER_COMMAND` 为**原命令与全部参数**，例如 `python -m pytest -q 'test_case.py::test_name'`；自写 launch 脚本同样保留原调用与依赖。下面不再复制示例，也不改选定命令。若本包无法识别原脚本形式，报告该入口限制，不改为别的用例或自动换路。在最终 cwd 静态核对命令、实际副本和依赖解析，不导入用例；不确定则停止。

仅 `A6_INPUT_KIND=triton`：选定环境后、导入用例前必须执行 [Triton 分支资源检查](../../resources/triton.md)，完成上下文复用检查和反向适用性判断，留存 `triton-compat.json`；未完成不得启动。修复仅引用[源码修复与原生编译](../../references/environment.md#triton-native-context)。非 Triton 输入跳过此分支。签收后禁止覆盖副本或改动命令、cwd。

```bash
if [ "${A6_INPUT_KIND:-}" = triton ]; then
    python -B "$A6_SKILL_DIR"/scripts/check_triton_compat.py pre "$A6_RUN" npusim "$TRITON_CACHE_DIR" -- "$A6_USER_COMMAND" || exit 2
fi
```

在本轮目录按[配置确认](../../configuration/SKILL.md)完成输入归一、环境适配并生成最终独立配置，再按[资源检查](../../resources/SKILL.md)准备预算参数。两阶段未完成不启动；不得修改SDK、用户原文件或在用共享配置。仅复制配置或设置环境变量不证明消费者会读取它。下例限已核实支持`CAMODEL_CONFIG_PATH`的消费者；其他版本先核实隔离传参方式，不猜。

运行前按[日志保留方式](../../references/cycle-performance.md#运行前确认日志保留方式)核实本包：官方保留能力优先。下例同步尾部**仅适用**已确认在 USER_APP 返回后清理 `cwd/log`、`cwd/run_log` 和 `CAMODEL_LOG_PATH` 的 SDK；必须确认这三个源应存在，且 `$A6_RUN/preserved` 不在任何清理范围内、尚不存在。其他 SDK 使用其实际保留接口，不盲套路径。尾部只复制，不启动或终止用户进程；不在原 Python 自然退出前复制。

```bash
# 配置与资源子skill的准备片段已在同一bash中执行。
: "${A6_USER_COMMAND:?保留本轮原命令与全部参数}"
: "${MODEL_CONFIG:?先完成配置确认}" "${A6_FINAL_THREADS:?最终线程}"
: "${A6_EFFECTIVE_CPUS:?有效CPU}" "${A6_RESOURCE_MODE:?资源预算模式}"
declare -p A6_RESOURCE_ARGS >/dev/null 2>&1 || exit 1
test -f "$MODEL_CONFIG" || exit 1
export CAMODEL_CONFIG_PATH="$MODEL_CONFIG"
# 任务由既有服务管理时先取得其执行槽；本机独立运行时直接采样。不能复用排队前快照。
if [ "${A6_INPUT_KIND:-}" = triton ]; then
    python -B "$A6_SKILL_DIR"/scripts/check_triton_compat.py check "$A6_RUN" npusim "$TRITON_CACHE_DIR" -- "$A6_USER_COMMAND" || exit 2
fi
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
export A6_SIM_SOC
export A6_MODEL_THREADS="$A6_FINAL_THREADS"
python -B "$A6_SKILL_DIR/scripts/capture_environment.py" --run-dir "$A6_RUN" --route npusim || exit 2
export A6_RUN A6_SKILL_DIR
# 保留本包认可的原首 token（Python用例为python）；整段一个USER_APP，不加exec或set -e。
USER_APP="$A6_USER_COMMAND"$'\n''app_rc=$?
printf "%s\n" "$app_rc" > "$A6_RUN/app-exitcode"
python -B "$A6_SKILL_DIR/scripts/preserve_logs.py" --output "$A6_RUN/preserved" --app-exit "$app_rc"
retention_rc=$?
printf "%s\n" "$retention_rc" > "$A6_RUN/retention-exitcode"
exit "$app_rc"'
status=0
python -u -m "$A6_SIM_MODULE" record "$USER_APP" \
    -s "$A6_SIM_SOC" -o "$A6_RUN/profile" > "$A6_RUN/run.log" 2>&1 || status=$?
printf '%s\n' "$status" > "$A6_RUN/exitcode"
# SDK 可能不传递内层失败；保全状态、收据、app码分别核对，缺失也失败。
retention_status=0
python -B - "$A6_RUN" <<'PY' || retention_status=$?
import json, sys
from pathlib import Path
run = Path(sys.argv[1])
receipt = json.loads((run / 'preserved/retention-receipt.json').read_text())
app_rc = int((run / 'app-exitcode').read_text())
if (int((run / 'retention-exitcode').read_text()) != 0 or
        receipt['retention_rc'] != 0 or not receipt['all_manifests_equal'] or
        receipt['app_rc'] != app_rc):
    raise SystemExit('日志保全失败：检查 run.log、独立退出码及保全收据')
print('APP_EXIT=%s RETENTION_EXIT=0' % app_rc)
PY
printf '%s\n' "$retention_status" > "$A6_RUN/retention-check-exitcode"
test "$retention_status" -eq 0 || exit 1
# 默认：按 references/cycle-performance.md 做运行后轻量汇总，保留原 status。
# 输出模型实际配置、各 kernel cycle、按频率换算的模拟时间；缺项明确报原因。
```

示例执行 256 个 FP32 元素加一，与 CPU 逐元素精确比较，写出 `result.json` 和 `process-maps.txt`。其中 `checks=1` 表示对整个输出张量进行一次精度比较，`elements=256` 是比较的元素数。其他用例按实际比较项目记录，不能照抄固定计数。示例不注入预编译库；上下文复用源码修复及 `TRITON_ALWAYS_COMPILE` 的适用范围见环境文档。

小 shape 也可能耗费较多宿主时间；初始化、执行和收尾时间不是 kernel 性能。命令将日志写入本轮 `run.log`，可在另一个终端用 `tail -f` 观察。若版本支持 heartbeat/phase，可结合 CPU/内存、task 完成、指令进度及数值输出判断；心跳存在本身不证明 kernel 持续推进，不假定固定心跳周期。

需要参数时设置 `A6_USER_COMMAND`，例如 `python -u user_app.py 3`；pytest 可用 `python -m pytest -q test_case.py::test_name`，保留选择范围和后面的保全与退出尾部。入口/参数含空格或引号时按 shell 规则引用，并核对本包解析后的入口、cwd、参数和 `is_python`；不要为包装 Python 命令而额外加 `bash -c`、`env` 或独立 launcher 替换首 token；原输入本身为 launch 脚本时核其原调用是否受本包支持。`exitcode` 是 SDK 状态，`app-exitcode` 是原应用状态，`retention-exitcode` 与 `retention-check-exitcode` 是保全状态；任何一个 0 都不替代其他检查。先跑一个合法的小 shape，再按任务扩大覆盖，不直接启动大量参数组合。

### Cube/Vector 用例：FA 与分组 GEMM

[assets/tests](../../assets/tests) 中另有 FA 前向/反向和分组 GEMM。kernel 文件保留在 `sources/`，FA 小尺寸输入及 golden 随用例携带；入口分别为 `run_fa.py`、`run_gemm.py`。运行方法、shape、比较规则与来源见 [CV 用例说明](../../references/cv-cases.md)。

验证完整 skill 时分别运行 `assets/vector_add.py`、FA、GEMM，每个用独立进程、工作目录和缓存。以实际编译元数据中的 `mix_mode` 判断是否生成 Cube/Vector 混合产物，不能只因测试名叫 FA/GEMM 就断言已覆盖两种执行单元。

### 常用选项

- `record "命令"`：执行并记录。`-s "$A6_SIM_SOC"` 选择当前 CANN 支持的 CLI 型号；例如某些 A6 包使用 Ascend960 映射 dav_9201。不要直接填独立 ESLMODEL 包名。
- `-o 路径`：归档输出根目录；其中可能使用 `npusim_*` 或 `cannsim_*` 命名，以本轮实际输出为准。
- `-g`：执行后生成完整报告；不是轻量性能汇总的前提，每轮仍默认读取已有 cycle 和有效模型配置。
- `-n`：AI core 日志选择，如 `all`、`0`、`0-2,5`，不是主机线程数或 kernel 的 grid。
- `report -e 归档目录 -o 报告目录`：根据已有日志生成报告，无需重跑算子。

具体版本的选项以 `python -m "$A6_SIM_MODULE" record --help` 和 `report --help` 为准。

### 资源与退出异常

- 数值 PASS 后发生 SIGSEGV 仍是退出失败。保留栈和实际库映射，独立检查上下文生命周期；此处源码修复只覆盖 Triton loader，不代表 autograd 或完整 FA 已修复，也不保证修复所有崩溃。
- 每次新增启动都执行资源子skill；本任务由服务管理时其准入与机器锁不变，默认先顺序运行，不套用其他机器的预算。
- 退出码 137 在常见 shell 约定下可能表示 SIGKILL，但不能单凭它认定 OOM。结合监督器、内核或 cgroup 记录确认来源；记录缺失时保留未知。该状态不授权终止或清理任何进程，尤其不能仅凭文件名判断进程归属。

## 3. 默认汇总 cycle、模型配置与估计时间

每次运行结束后，无需再次确认，按 [默认性能汇总](../../references/cycle-performance.md) 读取本轮 SDK 报告/数据库，输出目标 kernel 的 cycle、实际模型配置及按核频率换算的模拟执行时间。优先读已有产物，必要时仅离线解码；不为补报告重跑模型。失败、未结束或没有可靠时序时也输出状态及具体缺项，不静默填零。

`time_us = cycle / frequency_ghz / 1000`。核频率必须与实际模型配置核对；这是模型估计的设备执行时间，不是宿主剩余运行时间。逐 kernel/task 隔离 warmup，任务跨度、SDK 指令跨度和整芯片 cycle 分列；默认结果表及可直接执行的读取命令见上述说明。

`A6_MODEL_THREADS` 只是期望值，加载器只导出它，不自动写入模型配置。生效值须由当前消费者和日志确认：部分模型从 JSON 的 `sysconf.esl_top_thread_cnt` 取值，并打印 `Using config from SO dir`、`Alias` 或 `Override`；另一些版本读取 CFG 或其他配置。别名日志不证明读取了同名 CFG。先核配置路径、字段和优先级，再在不影响在用安装的前提下调整，最后核对本轮加载记录和有效值；没有消费者证据时报告未知。

## 4. 判定结果

Triton 输入须按 [运行后验收](../../resources/triton.md) 对照 `triton-compat.json` 核实际映射、符号、结果与自然退出，缺证不得通过。即使原进程失败也要另行写结果收据并校验，在独立验收 shell 恢复本轮变量后执行：

```bash
if [ "${A6_INPUT_KIND:-}" = triton ]; then
    python -B "$A6_SKILL_DIR"/scripts/check_triton_compat.py post "$A6_RUN" npusim || exit 2
fi
```

先读 [日志与结果判读](../../references/log-reading.md)。外层运行日志中的用户输出可能被 dashboard 截断；按本轮收据选择内层原始归档，不拼接多个 attempt。设备计时须与该轮二进制读值核对，不能拿截断的 `delta` 或 JSON 作判定。

同时核对：编译及 kernel 执行完成、非空数值比较通过、用户进程正常退出。模拟器返回 0 本身不证明算子执行过；配置缺失或提前退出也必须通过实际输出识别。

浮点比较按用例约定容差，整数精确比较；预期有限的输出检查 Inf/NaN。不自动放宽容差。区分编译失败、计算错误、结果正确但退出异常、超时/主动停止、测试输入不合法。数值 PASS 后 SIGSEGV 不算整个运行通过。

保留测试源码和参数、环境/编译器版本、结果与误差、退出码、主日志；需要定位时保留缓存和 IR。证明模型版本要记录实际用户 Python 进程的 `/proc/<pid>/maps`，核对模型 `.so` 的真实路径与 SHA-256；SoC 字符串、目录名和 `CA_MODEL_PATH` 单独都不足以证明。

示例的 `result.json` 只列出路径含 `camodel` 且当前可读取的库；完整映射保存在 `process-maps.txt`。有 `(deleted)`、不可读取映射或库清单为空时，来源验证未完成，不能把清单缺项当作没有异常。

无输出时结合进程 CPU、日志大小/修改时间和 kernel/task 进度判断。先顺序运行，按资源增加并发。日志清理只针对已完成且属于本任务的运行目录，并保留上述证据。
