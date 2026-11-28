#!/usr/bin/env bash
# source 此文件；不创建运行目录、不初始化设备、不修改模型配置。
_a6_activate() {
    local config=${1:-} key value
    if [[ -z "$config" || ! -f "$config" ]]; then
        echo '用法: source /path/to/skill/scripts/activate.sh /path/to/environment.local.sh' >&2
        return 1
    fi
    export A6_SKILL_DIR
    A6_SKILL_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || return
    source "$config" || return
    for key in A6_PYTHON_ENV A6_CANN_ENV_SCRIPT A6_TOOLCHAIN A6_HIVMC_BIN A6_BISHENG_BIN A6_RUN_ROOT; do
        value=${!key}
        if [[ "$value" != /* ]]; then echo "$key 必须配置为绝对路径" >&2; return 1; fi
    done
    for value in "$A6_PYTHON_ENV/bin/activate" "$A6_CANN_ENV_SCRIPT"; do
        if [[ ! -f "$value" ]]; then echo "文件不存在: $value" >&2; return 1; fi
    done
    for value in "$A6_PYTHON_ENV/bin/python" "$A6_TOOLCHAIN/bin/bishengir-compile" "$A6_HIVMC_BIN/hivmc-a5" "$A6_BISHENG_BIN/bisheng"; do
        if [[ ! -x "$value" ]]; then echo "可执行文件不存在: $value" >&2; return 1; fi
    done
    if [[ ! -d "$A6_TOOLCHAIN/lib" || -z "${A6_SIM_SOC:-}" || ! "${A6_MODEL_THREADS:-}" =~ ^[1-9][0-9]*$ ]]; then
        echo '检查工具链 lib 目录、A6_SIM_SOC 和正整数 A6_MODEL_THREADS' >&2; return 1
    fi
    for key in A6_MODEL_ENV_SCRIPT A6_NPU_UTILS_SO A6_BUILD_MANIFEST A6_MODEL_CONFIG; do
        value=${!key}
        if [[ -n "$value" && ( "$value" != /* || ! -f "$value" ) ]]; then
            echo "$key 必须留空或指向存在的绝对文件路径" >&2; return 1
        fi
    done
    source "$A6_PYTHON_ENV/bin/activate" || return
    source "$A6_CANN_ENV_SCRIPT" || return
    if [[ -n "${A6_MODEL_ENV_SCRIPT:-}" ]]; then source "$A6_MODEL_ENV_SCRIPT" || return; fi
    export PATH="$A6_TOOLCHAIN/bin:$A6_HIVMC_BIN:$PATH"
    export BISHENG_INSTALL_PATH="$A6_BISHENG_BIN"
    export PROBE_NPU_UTILS="${A6_NPU_UTILS_SO:-}"
    export A6_MODEL_CONFIG="${A6_MODEL_CONFIG:-}" A6_SIM_SOC A6_RUN_ROOT A6_MODEL_THREADS
    export CANNSIM_NO_DELAY=1 TASK_QUEUE_ENABLE=0
}
_a6_activate "$@"
