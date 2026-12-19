---
name: a6-camodel
description: 用原生用户程序直接调用当前 CANN 包 CAModel，保留原命令、资源门与结果证据。
---

# 直接 CAModel 程序运行路径

输入 `warmup=auto|on|off`（默认 auto），`purpose=accuracy|performance|both|unspecified`（默认 unspecified），`scope=launch|window|cold`。CCE/native 按目标做[预热预检](../../references/cce-warmup.md)，先向用户展示冲突和原因。含精度、冷启动或已有有效预热不追加；目的或证据不明先澄清。仅独立性能 launch 可申请注入：auto 等明确同意，on 仍须安全审查与审批，off 保留原逻辑。Triton 和 sim 文件加载不使用 CCE 注入。

| 输入合同 | 内容 |
|---|---|
| 支持输入 | Python 脚本、`python -m pytest`/pytest 用例、Triton 用例、自写 launch kernel 执行脚本；已有原生程序按其原启动合同执行 |
| 配套输入 | 原命令与全部参数、pytest 选择范围、工作目录、本地模块与数据、原数值 oracle/容差；所选 CANN 包；Python程序需原生解释器，Triton才需匹配编译工具链 |
| 不适用输入 | 完整 cases 走 [sim](../sim/SKILL.md)；普通 `.o` 加原用例信息走其 [adapter](../sim/adapter/SKILL.md)，不把 raw bin 当 Python 程序 |
| 实际执行链 | 原生解释器/原 launch 程序 → 用户用例 → CANN runtime/driver → 同包 CAModel；不经 npusim record，不运行 `./sim` |

[根入口](../../SKILL.md) 先确认类型/方式：程序默认进入npusim子流程，仅其在默认选择下确认缺少npusim时转来本路径；用户明确选择直接 CAModel 时直接进入本路径。任何运行失败都不构成自动换路理由。`A6_SKILL_DIR` 始终指 `A6-npusim` 根，脚本、配置、资产和性能说明仍只共用一份。

## 1. 确认环境与同包运行库

先确认 **CANN包路径/环境脚本、用例路径、原命令/全部参数/cwd/stdin**，保留已确认类型与 `A6_EXECUTION_SOURCE`。Python/pytest 需要原解释器及实际模块；Triton 必须给出 `A6_PYTHON_ENV` 及其 torch/torch_npu/Triton Ascend、编译器/BC/hivmc/bisheng。非Python原生 launch 按原启动器与依赖检查，不强制 Triton 虚拟环境或工具链；公共helpers只需已确认的普通 `A6_NATIVE_PYTHON`。

复用已给可信配置中的明确值；一次列出已知缺项及用途并询问用户。补齐前不激活不完整环境、不启动；不暗选另一 CANN/Python，歧义路径仍询问。先只读核用例/依赖/数据可读、原启动器可执行、包路径归属及支持关系。禁止导入用户用例、真实pytest collection或设备初始化来探测。按 [环境配置](../../references/environment.md) 完成选定解释器身份、实际必需模块与工具检查：pytest调用必需pytest，Triton保留完整检查；必要模块“未找到”必须停止，不自动安装。

本路径没有 npusim 的外层包装；缺少 npusim 不等于缺少模型或 CANN runtime。无论显式进入还是默认回退，都须独立完成以下同包runtime/driver/模型库及配置检查，不能继承“缺npusim”作为兼容成功证据。环境检查完成后才可配置确认。

先只读核对当前包环境脚本、runtime/driver 消费者和模型配置合同。下列命令限已经确认支持此接入的包：`NPU_USE_MODEL=1`、`CAMODEL_SIM_TYPE=CA`，camodel 目录中的 `libruntime.so`/`libruntime_camodel.so` 与 driver 库优先，`CAMODEL_CALL_TYPE` **未设置**。这不是跨版本规则；sim 文件加载使用的 `CAMODEL_CALL_TYPE=1` 不可照抄。`ESL_HARDWARE_VERSION`、`ESL_SOC_VERSION` 由所选包已核实的环境给出，不从其他机器或实验抄型号。

在独立 Linux bash 中准备；沿用根目录的加载器，不新增启动器：

```bash
source /path/to/A6-npusim/scripts/activate.sh /path/to/environment.local.sh || exit 1
# activate.sh 会 source A6_CANN_ENV_SCRIPT 及可选的 A6_MODEL_ENV_SCRIPT。
# 两个脚本必须属于本次核对的环境；不要加载其他包模型环境。
: "${A6_NATIVE_PYTHON:?已确认的程序或公共helper解释器}"
test -x "$A6_NATIVE_PYTHON" || exit 1
# A6_MODEL_DIR 是已核实的同包 camodel 绝对目录，不是另一个下载包。
: "${A6_MODEL_DIR:?填写同包camodel目录}"
: "${ESL_HARDWARE_VERSION:?由当前包合同确定}" "${ESL_SOC_VERSION:?由当前包合同确定}"
[[ "$A6_MODEL_DIR" == /* ]] || exit 1
for lib in libruntime.so libruntime_camodel.so libnpu_drv.so libnpu_drv_camodel.so; do
    test -r "$A6_MODEL_DIR/$lib" || exit 1
    readlink -f "$A6_MODEL_DIR/$lib" || exit 1
    sha256sum "$A6_MODEL_DIR/$lib" || exit 1
done
# 先核对解析后的库仍为选定包；文件存在不证明实际被进程加载。
# 当前已核合同无需 LD_PRELOAD；若带有外置注入先停止核来源，不静默清除或沿用。
if [ -n "${LD_PRELOAD:-}" ]; then printf '先核对外置注入来源，尚未启动\n' >&2; exit 1; fi
export NPU_USE_MODEL=1 CAMODEL_SIM_TYPE=CA
export ESL_HARDWARE_VERSION ESL_SOC_VERSION
unset CAMODEL_CALL_TYPE
export LD_LIBRARY_PATH="$A6_MODEL_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
ulimit -n 65536
ulimit -c 0
```

`A6_SIM_SOC` 只在 npusim 的 record 合同需要时填写；本直接路径不拿它构造 record 命令，也不能据它证明模型身份。模型环境需要额外脚本时用现有 `A6_MODEL_ENV_SCRIPT`。其他包若库名、变量或独立配置合同不同，先核实际消费者再调整，不以失败后换路试跑代替核对。

## 2. 独立输入、缓存与依赖

原命令先冻结：记录解释器/入口版本、argv、原 cwd、pytest 节点及选择选项、源码/输入 SHA、dtype/shape/grid、CPU 参考和容差。不得把任意输入改为 vector_add，也不扩 pytest 收集范围。复制本地依赖闭包与输入时保留相对布局；第三方包继续使用既有解释器环境，不要求复制 torch、numpy 或 pytest。

```bash
: "${A6_RUN_ROOT:?指定运行父目录}" "${A6_INPUT_DIR:?原用例及本地依赖根目录}"
[[ "$A6_INPUT_DIR" == /* ]] && test -d "$A6_INPUT_DIR" || exit 1
mkdir -p "$A6_RUN_ROOT" || exit 1
A6_RUN=$(mktemp -d "$A6_RUN_ROOT/camodel_XXXXXXXX") || exit 1
export A6_RUN
printf '本轮运行目录：%s\n' "$A6_RUN"
mkdir -p "$A6_RUN/input" "$A6_RUN/cache/triton" "$A6_RUN/cache/xdg" \
    "$A6_RUN/cache/torch" "$A6_RUN/tmp" "$A6_RUN/log_ca" "$A6_RUN/process-logs" || exit 1
cp -a "$A6_INPUT_DIR/." "$A6_RUN/input/" || exit 1
# 默认原cwd是复制根；若原cwd是子目录，在此选择对应副本，不能改变相对输入解析。
A6_APP_CWD="$A6_RUN/input"
cd "$A6_APP_CWD" || exit 1
mkdir -p log/ub_log run_log || exit 1
export TRITON_CACHE_DIR="$A6_RUN/cache/triton" XDG_CACHE_HOME="$A6_RUN/cache/xdg"
export TORCH_EXTENSIONS_DIR="$A6_RUN/cache/torch"
export TMPDIR="$A6_RUN/tmp" TMP="$A6_RUN/tmp" TEMP="$A6_RUN/tmp"
export CAMODEL_LOG_PATH="$A6_RUN/log_ca" STARS_LOG_PATH="$A6_RUN/log_ca"
export ASCEND_WORK_PATH="$A6_APP_CWD" ASCEND_PROCESS_LOG_PATH="$A6_RUN/process-logs"
export PYTHONDONTWRITEBYTECODE=1
# 按原命令选择一行并填写真实入口与参数，不同时执行这些示例。
A6_APP_CMD=("$A6_NATIVE_PYTHON" -u user_app.py)
# A6_APP_CMD=("$A6_NATIVE_PYTHON" -m pytest -q 'test_case.py::test_name')
# 原自写launch脚本保留其原可执行文件、shell/解释器及参数，不能用另一用例替代。
```

检查入口 AST/import、文件读取和环境变量，核对本地模块解析到本轮副本。可用顶层 `find_spec`、逐层 `PathFinder` 和 distribution 元数据作不执行模块的检查；不要导入用户测试或查询有副作用的后端子模块来“探测可用性”，pytest collection 也可能执行模块。静态检查不能证明运行依赖完全兼容，动态导入或未能确定的数据路径应先说明缺项。

仅 `A6_INPUT_KIND=triton`：选定环境后、导入用例前必须执行 [Triton 分支资源检查](../../resources/triton.md)，完成上下文复用检查和反向适用性判断，留存 `triton-compat.json`；未完成不得启动。修复仅引用[源码修复与原生编译](../../references/environment.md#triton-native-context)。非 Triton 输入跳过此分支。签收后禁止覆盖副本或改动命令、cwd。

```bash
if [ "${A6_INPUT_KIND:-}" = triton ]; then
    python -B "$A6_SKILL_DIR"/scripts/check_triton_compat.py pre "$A6_RUN" CAModel "$TRITON_CACHE_DIR" -- "${A6_APP_CMD[@]}" || exit 2
fi
```

[FA/GEMM 用例](../../references/cv-cases.md) 说明完整本地依赖与入口，不依赖私有实验脚本。

## 3. 配置、即时资源门与原命令

在同一 bash 中先完整执行 [配置确认](../../configuration/SKILL.md)：输入归一 → 环境适配 → 独立最终配置与来源收据；再执行 [资源参数准备](../../resources/SKILL.md)。交付 `MODEL_CONFIG`、`A6_FINAL_THREADS`、`A6_EFFECTIVE_CPUS`、`A6_RESOURCE_MODE`、`A6_RESOURCE_ARGS`，不是只设置期望线程。当前消费者须已证明支持 `CAMODEL_CONFIG_PATH`；否则先核隔离传参合同并停止，不能猜。

下面原样复用共用 CPU 门，成功才直接执行数组中的原命令。服务管理时先取得其执行槽；本机独立运行时直接采样，不查询服务 API。exit 3 必须停在启动前，收到本轮真实用户答复后才允许填 `A6_CPU_LOAD_CHOICE`；选推荐值在新的独立配置目录生成配置、更新最终路径和线程再采样，选原值保留配置。exit 2 的容量/内存/数据/范围硬拒绝不能被任何选择绕过。不复用旧 allowed，不自动等待或重试。

```bash
# Direct CAModel launch begin
: "${MODEL_CONFIG:?先完成配置确认}" "${A6_FINAL_THREADS:?最终线程}"
: "${A6_RUN:?本轮目录}" "${A6_SKILL_DIR:?skill根目录}"
: "${A6_EFFECTIVE_CPUS:?有效CPU}" "${A6_RESOURCE_MODE:?资源预算模式}"
declare -p A6_RESOURCE_ARGS >/dev/null 2>&1 || exit 1
declare -p A6_APP_CMD >/dev/null 2>&1 || exit 1
test "${#A6_APP_CMD[@]}" -gt 0 && test -f "$MODEL_CONFIG" || exit 1
export CAMODEL_CONFIG_PATH="$MODEL_CONFIG"
printf '%s\0' "${A6_APP_CMD[@]}" > "$A6_RUN/argv.nul" || exit 1
printf '%s\n' "$PWD" > "$A6_RUN/cwd.txt" || exit 1
sha256sum "$MODEL_CONFIG" > "$A6_RUN/model-config.sha256" || exit 1
if [ "${A6_INPUT_KIND:-}" = triton ]; then
    python -B "$A6_SKILL_DIR"/scripts/check_triton_compat.py check "$A6_RUN" CAModel "$TRITON_CACHE_DIR" -- "${A6_APP_CMD[@]}" || exit 2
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
export A6_MODEL_THREADS="$A6_FINAL_THREADS"
python -B "$A6_SKILL_DIR/scripts/capture_environment.py" --run-dir "$A6_RUN" --route CAModel || exit 2
# 不加第二执行器；后台仅为了记录原进程PID，随后wait等待自然退出。
date -u +%Y-%m-%dT%H:%M:%S.%NZ > "$A6_RUN/started-at"
"${A6_APP_CMD[@]}" <&0 > "$A6_RUN/app.stdout" 2> "$A6_RUN/app.stderr" &
A6_APP_PID=$!
printf '%s\n' "$A6_APP_PID" > "$A6_RUN/app.pid"
app_rc=0
wait "$A6_APP_PID" || app_rc=$?
printf '%s\n' "$app_rc" > "$A6_RUN/app-exitcode"
date -u +%Y-%m-%dT%H:%M:%S.%NZ > "$A6_RUN/finished-at"
# 本独立bash结束；下面的结果/离线性能核对在结束后另做，不覆盖应用状态。
exit "$app_rc"
# Direct CAModel launch end
```

该片段把 stdout/stderr、原 argv、cwd、配置 SHA、开始/结束时间与原应用退出码留在独立目录；没有 npusim 清理尾部，不套 `preserve_logs.py` 的三源清理假设。退出后冻结本轮全部日志/trace、源码、输入和缓存清单/SHA；若使用已有监督器，保存其等价时间/退出记录，不创建第二套监督器。连接断开先核同一 PID/attempt 状态，不能当作退出或重新启动；没有自动超时、kill 或重试。

## 4. 进程身份、数值与自然退出

Triton 输入须按 [运行后验收](../../resources/triton.md) 对照 `triton-compat.json` 核实际映射、符号、结果与自然退出，缺证不得通过。即使原进程失败也要另行写结果收据并校验，在独立验收 shell 恢复本轮变量后执行：

```bash
if [ "${A6_INPUT_KIND:-}" = triton ]; then
    python -B "$A6_SKILL_DIR"/scripts/check_triton_compat.py post "$A6_RUN" CAModel || exit 2
fi
```

运行中在现有观察终端核对 `app.pid`、启动时间及原 argv，避免 PID 复用；原 launch 脚本有子进程时定位真正加载模型的用户进程，不拿 shell maps 充数。模型初始化后保存该用户进程 `/proc/<pid>/exe`、`cmdline`、`maps`（如本轮 `process-maps.txt`），检查实际 runtime、driver、模型库真实路径及 SHA-256 都来自选定包。附带向量/FA/GEMM 已输出完整映射；其他用户程序无此产物时在进程仍存活时只读保存，不为补 maps 再跑模型。不需要周期性全量 maps 采样或私有 observer。

- 检查配置加载日志与 `Override` 或该版等价证据：实际配置路径/SHA、有效线程、CA/PV 模式、核频率；export 和目录名不证明生效。
- 原数值比较须非空且通过，保留逐项误差、有限值、元素数、原容差；未提供 oracle 时写“数值未验证”，不以退出 0 冒充正确。
- 原应用返回 0、模型任务完成及该版收尾标记分别检查。数值 PASS 后 SIGSEGV 仍是退出失败；不得用 `os._exit()` 或额外 reset 掩盖。
- 空库清单、`(deleted)`/不可读映射、进程提前结束导致没取到身份时明确缺证；不要将 shell 环境当作实际加载证明。
- `case/top.json` 等错误逐条结合当前消费者与最终状态诊断，不能泛化成“直接路径应忽略的噪声”。

## 5. 官方离线性能与交付

按 [日志与结果判读](../../references/log-reading.md) 读取本轮 `app.stdout`/`app.stderr` 与模型原始产物，然后必须执行 [共同 cycle、配置与估计时间流程](../../references/cycle-performance.md)。优先读现有 SDK summary/DB，缺少时只使用**同包官方离线 decoder/report**处理已完成的 trace；不再 record，不借外部 npusim 运行包装证明直接路径，不另写二进制解析器。原生运行解释器缺少 npusim 但另有已核对的同包离线工具环境时，可仅用其报告工具并记录版本；如果同包工具本身不存在，报告性能缺项，不安装、不换模型、不重跑。

逐 kernel/task 隔离 warmup 与多 launch，保留记录格式、核编号、配对失败/缺项、有效频率来源；分别报告 SDK 指令 cycle 和可获得的整任务周期，按 `cycle / frequency_ghz / 1000` 换算估计微秒。宿主墙钟单列，PV/频率未知/边界不明不伪造完整性能。

交付注明 `入口=直接 CAModel`、实际原命令、配置/模型身份、数值/执行/自然退出各自结论、逐目标性能与证据路径。文档接线或离线 stub 通过不等于模型实跑；一次数值通过也不等于全部性能字段已验证。
