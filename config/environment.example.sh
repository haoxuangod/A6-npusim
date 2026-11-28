# 复制为 environment.local.sh 后填写。配置由 bash source 执行，仅加载可信文件。
# 必填：绝对路径。工具链 bin/ 与 lib/meta_op.*.bc 必须成套。
A6_PYTHON_ENV=/path/to/python-env
# A6_CANN_ENV_SCRIPT 指向所选 CANN 包；按模块位置及 --help 核实
# 它提供 npusim.main 还是 cannsim.main，不仅凭包名或版本号推断。
A6_CANN_ENV_SCRIPT=/path/to/ascend-toolkit/set_env.sh
# A6_TOOLCHAIN 需要 bin/bishengir-compile 与 lib/meta_op.*.bc。CANN 包里常有 bisheng
# 却没有 bishengir-compile，此时单独指向一份自己构建的工具链。
A6_TOOLCHAIN=/path/to/toolchain
A6_HIVMC_BIN=/path/to/hivmc/bin
A6_BISHENG_BIN=/path/to/bisheng_compiler/bin
A6_RUN_ROOT=/path/to/cannsim-runs
A6_SIM_SOC=Ascend960
# 仅为期望线程数；加载器不写模型配置，生效值须按实际消费者及日志确认。
A6_MODEL_THREADS=4

# 可选：CANN 尚未加载模型环境时，额外 source 此脚本。
A6_MODEL_ENV_SCRIPT=
# 可选：经当前 Python/Triton/CANN ABI 验证的上下文复用 .so；留空使用原生实现。
# 仅在独立诊断确认需要时配置；SIGSEGV 不自动证明需要此适配。
A6_NPU_UTILS_SO=
# 可选：用于追溯构建的记录，以及从失败日志确认的模型配置路径。
A6_BUILD_MANIFEST=
A6_MODEL_CONFIG=
