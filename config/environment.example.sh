# 复制为 environment.local.sh 后填写。仅加载可信shell文件。
# 先确认用例路径/类型和执行方式，再由所选子流程一次询问缺项。
# 有限值：triton | python（非Triton，含pytest） | native | cases；不能从.py猜。
A6_INPUT_KIND=
# 来源：explicit（用户指定） | default（未指定）；不能自行改变来源以触发回退。
A6_EXECUTION_SOURCE=
# 必填：用户选定的CANN包脚本、运行父目录，绝对路径。
A6_CANN_ENV_SCRIPT=/path/to/ascend-toolkit/set_env.sh
A6_RUN_ROOT=/path/to/model-runs
# Triton必需；普通Python可选；native/cases不要填无关Triton虚拟环境。
A6_PYTHON_ENV=
# 无A6_PYTHON_ENV时必须填写已确认解释器绝对路径（程序或普通helpers）。
# 有A6_PYTHON_ENV时可留空，或明确为它的bin/python，不允许相互冲突。
A6_NATIVE_PYTHON=
# 仅Triton必需：bin/bishengir-compile与lib/meta_op.*.bc须成套。
A6_TOOLCHAIN=
A6_HIVMC_BIN=
A6_BISHENG_BIN=
# 仅npusim的record需要；以选定包的支持关系填写，不抄其他机器。
A6_SIM_SOC=
# 留空=未指定：先读模型默认，再按 configuration/SKILL.md 自动适配。
# 非空仅作明确期望输入；加载器不写模型配置，不证明已经生效。
A6_MODEL_THREADS=

# 可选：CANN尚未加载模型环境时，额外source同包可信脚本。
A6_MODEL_ENV_SCRIPT=
# 可选：工具链构建来源记录，以及从失败日志确认的诊断配置路径。
A6_BUILD_MANIFEST=
A6_MODEL_CONFIG=
