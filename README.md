# A6-npusim

面向可迁移使用的 A6 模拟器操作文档、配置模板和小尺寸测试资产。此仓库不包含 CANN SDK、Triton/编译器安装包或 CA Model 模型库，也不自动安装依赖、修改 CANN、安装 Git hook 或运行模型。

## 目录与入口

文件夹和 GitHub 仓库名称为 `A6-npusim`，skill 内部标识为 `a6-npusim`。从 [SKILL.md](SKILL.md) 开始，按输入只选一条路径：

- [Triton 算子](triton/SKILL.md)：Python/Triton 用例经实际安装的 `npusim.main` 或 `cannsim.main` 启动。
- [CAMODEL 直跑](camodel/SKILL.md)：已有与模型匹配的 bin、任务/队列/拓扑配置和输入数据时，调用该包 `sim`；不是直接执行任意 raw bin，也不再包一层 record。

| 目录 | 用途 |
|---|---|
| `config/`、`scripts/` | 本地环境配置模板和加载器 |
| `assets/` | 连通性、FA 与分组 GEMM 用例及来源记录 |
| `references/` | 环境、日志、异常、周期分析和准入规则 |
| [experiences](experiences/launch_cpp_multi_case_session.md) | 会话复用的通用方法与边界 |
| [issues](issues/0001%20明确cycle统计范围与耗时换算条件.md) | 待处理建议，记录不代表已经实现 |
| [tests](tests/test_portable_fa_data_path.py) | 不导入设备依赖的轻量回归 |

两条入口共用环境与资产，结束后分别核对数值、执行、退出状态，并执行同一套日志及 cycle 汇总。会话复用文档仅说明评估方法，不是现成的自动批量入口。

## 前提与配置

实际模拟器流程面向 **Linux + bash**，依赖 `/proc`、Linux 共享库及目标包支持的主机架构。Windows 上可做文档和轻量静态检查，不代表 Windows 原生能运行这些模型。

用户需自行合法取得并配置兼容的 CANN/模型、Python 环境及编译工具链：Triton 路径需要 torch、torch_npu、Triton Ascend、成套 `bishengir-compile`/`meta_op.*.bc`、hivmc 和 bisheng；直跑路径需要其模型加载器要求的完整任务资产。不要按机器目录名或包名推断兼容性。

首次使用，将 [environment.example.sh](config/environment.example.sh) 复制为本地配置，填写绝对路径。`*.local.sh` 已由该 skill 忽略，不能把实际机器路径配置提交到仓库。配置通过 shell source 执行，只加载可信内容：

```bash
cp /path/to/A6-npusim/config/environment.example.sh \
   /path/to/A6-npusim/config/environment.local.sh
# 编辑 environment.local.sh，替换所有 /path/to/ 占位路径后再加载。
source /path/to/A6-npusim/scripts/activate.sh \
       /path/to/A6-npusim/config/environment.local.sh || exit 1
```

加载器只检查路径、加载环境和导出变量，不安装软件、不初始化设备、不写模型配置。`A6_MODEL_THREADS` 是期望值，不证明模型实际采用；上下文复用库 `A6_NPU_UTILS_SO` 可选，须经当前 ABI 和故障证据确认。模型目录、cwd 配置、JSON/CFG 优先级按实际消费者核查，不套用某一版本的行为；任何调整都不得影响在用安装。完整变量说明与无设备初始化的检查示例见 [环境文档](references/environment.md)。

## 验证范围

静态审查、哈希一致、YAML/JSON 解析、shell 语法或以下轻量回归通过，都不证明 CANN 兼容、模型实际运行、数值正确、收尾正常或性能有效：

```bash
# 在 A6-npusim 仓库根目录执行。
python -m unittest discover -s tests -p 'test_portable_fa_data_path.py' -v
```

该测试仅从 `fa_all.py` 提取数据路径赋值及 guard，检查缺失/空配置报错和显式路径保留，不导入 torch/Triton、不加载 `.pt`、不运行模型。实际模型验收须按子入口在目标 Linux 环境独立执行；静态检查和历史运行记录不能作为当前环境的实跑通过证明。

随附 vector_add、FA、分组 GEMM 的参数和比较规则见 [CV 用例](references/cv-cases.md)。数值通过与自然退出分开验收；性能解释的进一步改进仍在待处理 issue 中，不能声称已完成。

## 贡献与准入

共享内容遵循 [准入规则原文](references/skill-admission.md)。这是规则文档快照，**没有自动安装 hook、CI 或语义评审后端**；规则中的门禁与裁决协议不是本仓库已经部署的功能。

三条准入边界：

1. 不固化单次运行标识、临时路径、账本或原任务位置；保留稳定工具入口和真实数据合同。
2. 不把任务素材、经验阈值、专属答案或词表写成通用方法；规则也覆盖脚本和配置默认值。真实 API、必要参数和明确隔离的测试夹具可以保留。
3. 不将修订历史、尝试轮次或旧失败轨迹写成当前要求；改成可执行的现象、风险、处理和验证条件。

提交前自检三问：

1. 换内容、运行或代码库后，该方法是否仍有意义且可执行？
2. 名称、数值、路径、判断是稳定接口必需，还是依赖当前任务或尝试历史？
3. 读者能否直接知道做什么、为什么、如何验证，而不必复原任务经过？

审查应针对拟提交版本和完整上下文；搜索命中不是自动违规，未命中也不等于完成语义审查。保留操作入口、验证条件和安全边界，不能为去机器信息删成空索引。

## 来源、许可与发布边界

`assets/tests/provenance.json` 保存测试源码/数据的哈希、shape 和切片合同；其中 `original` 为历史来源集合的相对标签，不是当前可定位文件或下载地址，也不证明公开授权。`fa_all.py` 的分发适配仅涉及原测试数据路径配置；原始哈希、分发哈希及适配范围均在清单中记录。使用或更新资产时须核对源码差异、数据字节和分发哈希。

公开分发前，维护者须确认 `assets/tests/sources/` 的源码，以及 `assets/tests/data/fa_case3/` 中 q/k/v/do/res/dq/dk/dv 八份输入、梯度与 golden 数据的来源和再分发许可。不要把权属不明的资产视为已获授权。仅加载可信来源的 PyTorch 序列化文件。

仓库未提供许可证。SDK、编译器、模型和可选适配库另受各自许可约束，需自行获取，不随此仓库分发。发布前须独立审查 Git 历史及资产再分发授权；删除当前文件中的敏感信息不等于历史中的相同内容已删除。
