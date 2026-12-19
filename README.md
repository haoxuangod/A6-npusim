# A6-npusim

面向可迁移使用的 A6 模拟器操作文档、配置模板和小尺寸测试资产。此仓库不包含 CANN SDK、Triton/编译器安装包或 CA Model 模型库，也不自动安装依赖、修改 CANN、安装 Git hook 或运行模型。

输入 `warmup=auto|on|off`（默认 auto），`purpose=accuracy|performance|both|unspecified`（默认 unspecified），`scope=launch|window|cold`。CCE/native 按目标做[预热预检](references/cce-warmup.md)，先向用户展示冲突和原因。含精度、冷启动或已有有效预热不追加；目的或证据不明先澄清。仅独立性能 launch 可申请注入：auto 等明确同意，on 仍须安全审查与审批，off 保留原逻辑。Triton 和 sim 文件加载不使用 CCE 注入。

## 目录与入口

文件夹和 GitHub 仓库名称为 `A6-npusim`，skill 内部标识为 `a6-npusim`。从 [SKILL.md](SKILL.md) 开始，按输入只选一条路径：

| 输入 | 执行方式 |
|---|---|
| Python、pytest/Triton 用例、自写 launch kernel 脚本 | 默认 [execution/npusim](execution/npusim/SKILL.md)，保留原命令、参数、选择范围与依赖 |
| 上述程序在所选解释器/环境中确认缺少npusim，或明确指定直接运行 | [execution/CAModel](execution/CAModel/SKILL.md)：原生程序经同包 runtime/driver 直接执行模型 |
| 完整 cases 目录/清单及引用资产 | [execution/sim](execution/sim/SKILL.md)：先 [公共校验](references/sim-case-json.md)，通过后沿配置与即时资源门执行 |
| 普通 `.o` 加原用例信息 | [sim/adapter](execution/sim/adapter/SKILL.md) 离线准备后回同一 sim 公共校验，不是第四执行方式 |

缺少npusim仅指所选环境的模块不存在，不包括依赖损坏、权限/配置、资源拒绝或编译/数值错误；这些错误停止，不自动换路重跑。明确指定入口就按其选项，不可用则说明原因。已有 case 校验失败停止，不自动转 adapter 修补；通过后运行该包 sim，不再包一层 record。主入口先确认类型/方式，非导入式npusim探测仅在[npusim子流程](execution/npusim/SKILL.md)内执行。

| 目录 | 用途 |
|---|---|
| [configuration](configuration/SKILL.md) | 三类输入归一、环境适配与最终配置交付 |
| [resources](resources/SKILL.md) | 紧贴启动的即时资源门（服务管理时在其槽内），拒绝时不启动 |
| `execution/` | npusim、直接 CAModel 与 sim 三种执行方式；Triton 是输入类别 |
| `config/` | 可复制的环境配置模板；不存机器专属配置 |
| `scripts/` | 环境加载、模型配置、资源检查、日志保全、统一 case 校验和离线适配工具 |
| `assets/` | 真实模型用例、输入及 golden 数据；`assets/tests/` 保持原相对布局和来源记录 |
| `references/` | 环境、日志、周期分析、case 格式和准入规则 |
| [references/experiences](references/experiences/launch_cpp_multi_case_session.md) | 通用经验参考，不是默认运行步骤 |
| [references/issues](references/issues/0001%20%E6%98%8E%E7%A1%AEcycle%E7%BB%9F%E8%AE%A1%E8%8C%83%E5%9B%B4%E4%B8%8E%E8%80%97%E6%97%B6%E6%8D%A2%E7%AE%97%E6%9D%A1%E4%BB%B6.md) | 待处理建议，不代表已实现能力 |
| [history](history/README.md) | 已退出主流程的历史问题与规避方法 |

配置确认、资源检查和三条运行路径各有子 skill，sim 下的 adapter 仅负责离线准备；共享工具只放 `scripts/`，解释性材料归 `references/`。开发自测、运行目录、日志、生成的 case、评审报告和验收证据放仓库外，不混入上述源码目录。

三条入口共用环境与资产，结束后分别核对数值、执行、退出状态，并执行同一套日志及 cycle 汇总。会话复用文档仅说明评估方法，不是现成的自动批量入口。

统一交付见 [根入口收尾](SKILL.md#统一结果交付三路共用)：三路结束后离线生成 `result.json` 和中文 `summary.txt`，用 `python3 -B scripts/validate_result.py --run-dir DIR` 从本轮证据重算核对。报告有效不等于运行成功，原始用例同名文件不得覆盖。

## 前提与配置

实际模拟器流程面向 **Linux + bash**，依赖 `/proc`、Linux 共享库及目标包支持的主机架构。Windows 上可做文档和轻量静态检查，不代表 Windows 原生能运行这些模型。

Triton 输入在所选环境内、导入用例前必须完成 [分支资源检查](resources/triton.md)；三入口共用的即时资源门默认读取 [资源策略](config/resources.json)。

顺序固定为：**明确用例类型 → 选择执行方式 → 子流程收齐参数并环境检查 → 配置确认 → 即时资源检查 → 执行**。主入口不激活CANN/Python、不探测后端。CANN包路径、用例路径必须明确；Triton额外必须明确Python环境路径。缺项一次列出用途并询问，补齐前不激活、不启动，不暗选其他安装；已有可信配置的明确值不重复问。

用户自行合法取得兼容的CANN/模型。只有Triton输入（npusim或CAModel）必须具备torch/torch_npu/Triton Ascend及成套 `bishengir-compile`/`meta_op.*.bc`、hivmc、bisheng；普通Python/pytest按原程序解释器与真实依赖检查，native launch不强制Triton。sim只检查cases、同包sim/模型库/配置，公共helpers可用已确认的普通Python，不要求Triton虚拟环境。普通 `.o` 仍只按现有adapter合同准备，不扩能力。不能按文件扩展名、机器目录名或包名推断类型/兼容性。

首次使用，将 [environment.example.sh](config/environment.example.sh) 复制为本地配置，填写绝对路径。`*.local.sh` 已由该 skill 忽略，不能把实际机器路径配置提交到仓库。配置通过 shell source 执行，只加载可信内容：

```bash
cp /path/to/A6-npusim/config/environment.example.sh \
   /path/to/A6-npusim/config/environment.local.sh
# 在所选子流程收齐输入，填写已确认类型、来源及该类型必需路径；不用的可选项留空。
source /path/to/A6-npusim/scripts/activate.sh \
       /path/to/A6-npusim/config/environment.local.sh || exit 1
```

加载器按需检查路径/权限、解释器身份及Triton必需模块，再加载环境和导出变量；不安装软件、不初始化设备、不写模型配置。npusim先以base加载并判断顶层存在性，再按最终选定方式补全检查；full成功也不是动态兼容证据，不替代子流程对原程序依赖和同包库的核验。`A6_MODEL_THREADS`默认留空：先读模型默认，再自动环境适配；非空只是有来源的期望输入，不证明模型采用。三入口先完成[配置确认](configuration/SKILL.md)，再执行[资源检查](resources/SKILL.md)（任务由服务管理时在其执行槽内，本机独立运行时直接用本机容量）；显式不适配须用户选择，资源不足仍不启动。缺省资源阈值是明确标注的保守启动策略，不是硬件极限或实测性能结论。需要上下文复用时，按[源码修复与原生编译](references/environment.md#triton-native-context)处理所用 Triton，不注入外置库。完整变量说明见[环境文档](references/environment.md)。

## 功能验证

实际功能用例是 `assets/vector_add.py` 和 `assets/tests/` 下的 FA、分组 GEMM；后者包含运行入口、算子源码、输入及 golden 数据。`assets/tests/sim/broadcast_to_AB_007_V121_AIV/` 另存一个 sim 文件加载路径的两任务原生 case（warmup AIC + broadcast AIV，无数值 oracle 与源码），按 [sim 原生 case 用例](references/cv-cases.md#sim-原生-case-用例) 接入 sim 文件加载入口。按 [CV 用例](references/cv-cases.md) 的完整流程准备环境、配置、资源与独立运行目录，再运行和比较结果，不直接对源码目录批量收集执行。

数值结果、自然退出、配置生效和性能证据分别验收。静态审查、哈希检查或工具开发自测通过，都不能代替模型实跑；开发自测在仓外维护，不随 skill 分发。性能解释的进一步改进仍在待处理 issue 中，不能声称已完成。

Linux/WSL采样helper为一次性缺省门，不是新调度器；受限cgroup/affinity交现有服务，不支持时拒绝。实际模型验收与fresh-agent行为验证须在目标环境独立执行；静态检查和历史记录不能作为当前实跑通过证明。

## 贡献与准入

共享变更按 [Skill变更审核规范v2](references/skill-admission.md) 审查。先阅读完整原文，按 M1–M10 检查完整候选包（主入口、参考文件、模板、继承规则及跨文件关系）和完整执行路径，而非仅patch。嵌套skill独立准入，各候选只含自有文件；交接变化用 `handoff_clauses` 提供对端条款/来源/摘要，不据此重审对端实现。

输出严格采用v2五分项 JSON，分别判断scope_fit、evidence_support、useful_change、proportionality、contract_preservation；每项passed、reason、methods齐全，reason包含按原文要求定位的连续原文引文。accepted等于五个passed的逻辑与；存在硬性缺陷时不能用复杂度收益抵消。字段、引文和不通过时的最小修复要求以完整规范为准，不增加评分或额外裁决协议。

这是实验规范文档快照，**没有自动安装 hook、CI 或语义评审后端，不替换正式准入配置**；没有新建审核框架。准入通过只证明符合该规范，不证明真实执行、性能或成功率改进。工具检查可验证字节、链接或格式，不能代替独立语义评审。

## 来源、许可与发布边界

`assets/tests/provenance.json` 保存测试源码/数据的哈希、shape 和切片合同；其中 `original` 为历史来源集合的相对标签，不是当前可定位文件或下载地址，也不证明公开授权。`fa_all.py` 的分发适配仅涉及原测试数据路径配置；原始哈希、分发哈希及适配范围均在清单中记录。使用或更新资产时须核对源码差异、数据字节和分发哈希。

公开分发前，维护者须确认 `assets/tests/sources/` 的源码，以及 `assets/tests/data/fa_case3/` 中 q/k/v/do/res/dq/dk/dv 八份输入、梯度与 golden 数据的来源和再分发许可。不要把权属不明的资产视为已获授权。仅加载可信来源的 PyTorch 序列化文件。

仓库未提供许可证。SDK、编译器和模型另受各自许可约束，需自行获取，不随此仓库分发。发布前须独立审查 Git 历史及资产再分发授权；删除当前文件中的敏感信息不等于历史中的相同内容已删除。
