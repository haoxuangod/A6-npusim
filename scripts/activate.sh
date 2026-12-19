#!/usr/bin/env bash
# source 此文件；不创建运行目录、不初始化设备、不修改模型配置。
_a6_activate() {
    local config=${1:-} stage=${2:-full} key value selected
    if [[ -z "$config" || ! -f "$config" || ! -r "$config" ]]; then
        echo '用法: source /path/to/skill/scripts/activate.sh /path/to/environment.local.sh [base|full]' >&2
        return 1
    fi
    case "$stage" in base|full) ;; *) echo '未知环境检查阶段' >&2; return 1 ;; esac
    export A6_SKILL_DIR
    A6_SKILL_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || return
    source "$config" || return
    # 旧的完整Triton配置保留单参数调用；新流程必须先由agent明确类型。
    if [[ -z "${A6_INPUT_KIND+x}" ]]; then
        if [[ -n "${A6_PYTHON_ENV:-}" && -n "${A6_TOOLCHAIN:-}" && -n "${A6_HIVMC_BIN:-}" && -n "${A6_BISHENG_BIN:-}" ]]; then
            A6_INPUT_KIND=triton
        else
            echo '缺少已确认的 A6_INPUT_KIND，停止并询问用户' >&2; return 1
        fi
    fi
    case "$A6_INPUT_KIND" in triton|python|native|cases) ;; *) echo '未知 A6_INPUT_KIND，停止并询问用户' >&2; return 1 ;; esac
    for key in A6_CANN_ENV_SCRIPT A6_RUN_ROOT; do
        value=${!key}
        if [[ "$value" != /* ]]; then echo "$key 必须配置为绝对路径" >&2; return 1; fi
    done
    if [[ "$A6_INPUT_KIND" == triton && -z "${A6_PYTHON_ENV:-}" ]]; then
        echo 'Triton 缺少 A6_PYTHON_ENV，停止并询问用户' >&2; return 1
    fi
    if [[ -n "${A6_PYTHON_ENV:-}" ]]; then
        if [[ "$A6_PYTHON_ENV" != /* || ! -r "$A6_PYTHON_ENV/bin/activate" || ! -f "$A6_PYTHON_ENV/bin/activate" ]]; then
            echo 'A6_PYTHON_ENV 须指向可读的已选环境' >&2; return 1
        fi
        selected="$A6_PYTHON_ENV/bin/python"
        if [[ -n "${A6_NATIVE_PYTHON:-}" && "$A6_NATIVE_PYTHON" != "$selected" ]]; then
            echo 'A6_NATIVE_PYTHON 与所选 A6_PYTHON_ENV 身份冲突，不替换解释器' >&2; return 1
        fi
    else
        selected=${A6_NATIVE_PYTHON:-}
    fi
    if [[ "$selected" != /* || ! -f "$selected" || ! -x "$selected" ]]; then
        echo '缺少可执行的已选 A6_NATIVE_PYTHON（普通helper解释器也须确认）' >&2; return 1
    fi
    if [[ ! -f "$A6_CANN_ENV_SCRIPT" || ! -r "$A6_CANN_ENV_SCRIPT" ]]; then
        echo 'A6_CANN_ENV_SCRIPT 不存在或不可读' >&2; return 1
    fi
    # Model threads validation begin
    if [[ -n "${A6_MODEL_THREADS:-}" && ! "$A6_MODEL_THREADS" =~ ^[1-9][0-9]*$ ]]; then
        echo 'A6_MODEL_THREADS 须留空或为正整数' >&2; return 1
    fi
    # Model threads validation end
    for key in A6_MODEL_ENV_SCRIPT A6_BUILD_MANIFEST A6_MODEL_CONFIG; do
        value=${!key}
        if [[ -n "$value" && ( "$value" != /* || ! -f "$value" || ! -r "$value" ) ]]; then
            echo "$key 必须留空或指向可读的绝对文件路径" >&2; return 1
        fi
    done
    if [[ "$stage" == full && "$A6_INPUT_KIND" == triton ]]; then
        for key in A6_TOOLCHAIN A6_HIVMC_BIN A6_BISHENG_BIN; do
            value=${!key}
            if [[ "$value" != /* ]]; then echo "$key 必须配置为绝对路径" >&2; return 1; fi
        done
        for value in "$A6_TOOLCHAIN/bin/bishengir-compile" "$A6_HIVMC_BIN/hivmc-a5" "$A6_BISHENG_BIN/bisheng"; do
            if [[ ! -f "$value" || ! -x "$value" ]]; then echo "可执行文件不存在: $value" >&2; return 1; fi
        done
        local bc_found=0
        for value in "$A6_TOOLCHAIN"/lib/meta_op.*.bc; do
            if [[ -f "$value" && -r "$value" ]]; then bc_found=1; fi
        done
        if [[ "$bc_found" != 1 ]]; then echo '缺少可读的配套 meta_op.*.bc' >&2; return 1; fi
    fi
    # 所有已知路径缺项先停止，之后才加载可信环境；不启动用户程序。
    if [[ -n "${A6_PYTHON_ENV:-}" ]]; then source "$A6_PYTHON_ENV/bin/activate" || return; fi
    source "$A6_CANN_ENV_SCRIPT" || return
    if [[ -n "${A6_MODEL_ENV_SCRIPT:-}" ]]; then source "$A6_MODEL_ENV_SCRIPT" || return; fi
    A6_NATIVE_PYTHON=$selected
    "$A6_NATIVE_PYTHON" -B - "$selected" "$A6_INPUT_KIND" "$stage" <<'PY' || return
import os
import sys
if os.path.abspath(sys.executable) != os.path.abspath(sys.argv[1]):
    raise SystemExit('所选解释器身份不匹配: ' + sys.executable)
print('python:', sys.executable, sys.version.split()[0])
PY
    if [[ "$stage" == full && "$A6_INPUT_KIND" == triton ]]; then
        local -a module_paths=()
        for value in "${A6_MODULE_SEARCH_PATHS[@]}"; do module_paths+=(--path "$value"); done
        "$A6_NATIVE_PYTHON" -B "$A6_SKILL_DIR/scripts/probe_modules.py"             "${module_paths[@]}" -- torch torch_npu triton || return
        export PATH="$A6_TOOLCHAIN/bin:$A6_HIVMC_BIN:$PATH"
        export BISHENG_INSTALL_PATH="$A6_BISHENG_BIN"
    fi
    # 当前bash内的公共helpers用已确认解释器；不导出函数、不改原应用argv。
    python() { "$A6_NATIVE_PYTHON" "$@"; }
    export A6_NATIVE_PYTHON A6_INPUT_KIND
    export A6_MODEL_CONFIG="${A6_MODEL_CONFIG:-}" A6_SIM_SOC A6_RUN_ROOT A6_MODEL_THREADS
    export CANNSIM_NO_DELAY=1 TASK_QUEUE_ENABLE=0
}
_a6_activate "$@"
