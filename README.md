# A6-npusim

面向可迁移使用的 A6 模拟器操作文档、配置模板和小尺寸测试资产。此仓库不包含 CANN SDK、Triton/编译器安装包或 CA Model 模型库，也不自动安装依赖、修改 CANN、安装 Git hook 或运行模型。

## 目录与入口

文件夹和 GitHub 仓库名称为 `A6-npusim`，skill 内部标识为 `a6-npusim`。从 [SKILL.md](SKILL.md) 开始，按输入只选一条路径：

- [npusim/cannsim 程序运行路径](triton/SKILL.md)：Python/Triton 用例经实际安装的 `npusim.main` 或 `cannsim.main` 启动。
- [sim 文件加载路径](camodel/SKILL.md)：已有完整case可直接沿原流程；普通 `.o` 加原用例接口/输入可按 [原生 case JSON 规则与离线适配](references/camodel-case-json.md) 准备，再调用该包 `sim`；不是直接执行任意 raw bin，也不再包一层 record。

| 目录 | 用途 |
|---|---|
| [configuration](configuration/SKILL.md) | 三类输入归一、环境适配与最终配置交付 |
| [resources](resources/SKILL.md) | 紧贴启动的即时资源门（服务管理时在其槽内），拒绝时不启动 |
| `config/` | 可复制的环境配置模板；不存机器专属配置 |
| `scripts/` | 环境加载、模型配置、资源检查、日志保全和 case 离线适配工具 |
| `assets/` | 真实模型用例、输入及 golden 数据；`assets/tests/` 保持原相对布局和来源记录 |
| `references/` | 环境、日志、周期分析、case 格式和准入规则 |
| [references/experiences](references/experiences/launch_cpp_multi_case_session.md) | 通用经验参考，不是默认运行步骤 |
| [references/issues](references/issues/0001%20明确cycle统计范围与耗时换算条件.md) | 待处理建议，不代表已实现能力 |
| [history](history/README.md) | 已退出主流程的历史问题与规避方法 |

四个子 skill 分别承载配置确认、资源检查和两条运行路径；共享工具只放 `scripts/`，解释性材料归 `references/`。开发自测、运行目录、日志、生成的 case、评审报告和验收证据放仓库外，不混入上述源码目录。

两条入口共用环境与资产，结束后分别核对数值、执行、退出状态，并执行同一套日志及 cycle 汇总。会话复用文档仅说明评估方法，不是现成的自动批量入口。

## 前提与配置

实际模拟器流程面向 **Linux + bash**，依赖 `/proc`、Linux 共享库及目标包支持的主机架构。Windows 上可做文档和轻量静态检查，不代表 Windows 原生能运行这些模型。

用户需自行合法取得并配置兼容的 CANN/模型、Python 环境及编译工具链：npusim/cannsim 程序运行路径需要 torch、torch_npu、Triton Ascend、成套 `bishengir-compile`/`meta_op.*.bc`、hivmc 和 bisheng；sim 文件加载路径最终需要完整任务资产，可从原 `.o`、接口及输入按上述规则离线适配，不要求事先已有回放包。不要按机器目录名或包名推断兼容性。

首次使用，将 [environment.example.sh](config/environment.example.sh) 复制为本地配置，填写绝对路径。`*.local.sh` 已由该 skill 忽略，不能把实际机器路径配置提交到仓库。配置通过 shell source 执行，只加载可信内容：

```bash
cp /path/to/A6-npusim/config/environment.example.sh \
   /path/to/A6-npusim/config/environment.local.sh
# 编辑 environment.local.sh，替换所有 /path/to/ 占位路径后再加载。
source /path/to/A6-npusim/scripts/activate.sh \
       /path/to/A6-npusim/config/environment.local.sh || exit 1
```

加载器只检查路径、加载环境和导出变量，不安装软件、不初始化设备、不写模型配置。`A6_MODEL_THREADS`默认留空：先读模型默认，再自动环境适配；非空只是有来源的期望输入，不证明模型采用。两入口先完成[配置确认](configuration/SKILL.md)，再执行[资源检查](resources/SKILL.md)（任务由服务管理时在其执行槽内，本机独立运行时直接用本机容量）；显式不适配须用户选择，资源不足仍不启动。缺省资源阈值是明确标注的保守启动策略，不是硬件极限或实测性能结论。需要上下文复用时，按[源码修复与原生编译](references/environment.md#triton-native-context)处理所用 Triton，不注入外置库。完整变量说明见[环境文档](references/environment.md)。

## 功能验证

实际功能用例是 `assets/vector_add.py` 和 `assets/tests/` 下的 FA、分组 GEMM；后者包含运行入口、算子源码、输入及 golden 数据。`assets/tests/sim/broadcast_to_AB_007_V121_AIV/` 另存一个 sim 文件加载路径的两任务原生 case（warmup AIC + broadcast AIV，无数值 oracle 与源码），按 [sim 原生 case 用例](references/cv-cases.md#sim-原生-case-用例) 接入 sim 文件加载入口。按 [CV 用例](references/cv-cases.md) 的完整流程准备环境、配置、资源与独立运行目录，再运行和比较结果，不直接对源码目录批量收集执行。

数值结果、自然退出、配置生效和性能证据分别验收。静态审查、哈希检查或工具开发自测通过，都不能代替模型实跑；开发自测在仓外维护，不随 skill 分发。性能解释的进一步改进仍在待处理 issue 中，不能声称已完成。

Linux/WSL采样helper为一次性缺省门，不是新调度器；受限cgroup/affinity交现有服务，不支持时拒绝。实际模型验收与fresh-agent行为验证须在目标环境独立执行；静态检查和历史记录不能作为当前实跑通过证明。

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

仓库未提供许可证。SDK、编译器和模型另受各自许可约束，需自行获取，不随此仓库分发。发布前须独立审查 Git 历史及资产再分发授权；删除当前文件中的敏感信息不等于历史中的相同内容已删除。
