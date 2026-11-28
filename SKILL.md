---
name: a6-npusim
description: A6 模拟器入口：选择 Triton 算子或 CAMODEL 回放并汇总性能。
---

# A6-npusim 模拟器运行入口

先选择本次运行方式，再读取对应子 skill；**不是两套模拟器，也不重复运行同一个任务**。

| 子 skill | 适用输入 | 实际运行链 |
|---|---|---|
| [Triton 算子路径](triton/SKILL.md) | Python/Triton 用例、CPU 参考与运行时参数 | npusim/cannsim → 用户程序 → CANN runtime → CAMODEL |
| [CAMODEL 直跑路径](camodel/SKILL.md) | 已有 bin、匹配的任务/队列/拓扑配置和输入数据 | CANN 包内 sim → 加载任务与 bin → CAMODEL |

用户明确指定入口时沿该入口执行；否则根据已有输入选择。只有 Python 用例时不假装能直接回放 bin；缺 STC 不等于独立 CAMODEL 不可用。直跑不需要再包一层 npusim record。

## 先核对原始日志与结果

两条路径都先执行 [日志与结果判读](references/log-reading.md)：外层 dashboard 只用于观察进度，结果字段从本轮原始日志及二进制/结构化产物读取；不要为展示截断重跑成功模型。原生设备计数的频率未知时仅报 raw counter，不套用核频率。

## 两条路径共同的默认结果

每次运行结束后，两条子 skill **都必须执行** [cycle、模型配置与时间汇总](references/cycle-performance.md)，无需另问是否获取性能数据：

1. 输出实际模型身份、运行模式、配置路径/SHA、有效线程数和核频率及来源。
2. 输出逐 kernel/task 的**指令 cycle** 和 `cycle / frequency_ghz / 1000` 换算的**估计执行时间（微秒）**。
3. 有任务完成日志时另列整任务周期；不把 warmup、其它 kernel 或整芯片 cycle 混成单算子指标。
4. 单列数值判定、模型/用户进程退出、宿主耗时和原始证据路径。
5. 失败、未结束、缺 trace 或频率未知时明确列原因，不填虚假零值，不为补报告重跑模型。

优先读取本次已有 SDK summary/DB，必要时复用同包离线 decoder；不另写一套解析/计时口径。估计时间是模型设备时间，不是实际芯片测量，也不是宿主剩余运行时间。

## 共用资产与边界

- [环境配置](references/environment.md) 和 `scripts/activate.sh` 仍位于本入口目录，`A6_SKILL_DIR` 始终指向此根目录；两个子 skill 共用 `config/`、`assets/`，不复制第二份。
- 每轮独立目录和缓存，冻结原始输入/配置/二进制；不修改 SDK、原算法或原比较规则。
- 沿既有任务服务/监督器及机器执行锁运行；不因选择另一入口启动第二个模型或停止已有长跑。
- 数值通过、目标指令命中、性能取数和自然退出分别验收。某条入口未实跑时不称该入口已通过。

## 维护与准入

新增或修改共享内容前阅读 [准入规则原文](references/skill-admission.md)，按其中三条禁入内容与三项自检审查正文、引用、配置和脚本默认行为。保留真实接口、必要参数、验证条件与适用边界；单次运行轨迹、资源实测和机器路径留在项目证据中，不写成共享要求。

该规则是文档快照，仓库没有据此自动安装 hook、CI 或评审后端。其 PASS/VIOLATIONS 输出协议用于专门的准入审查，不替代运行结果报告。公开使用前还须核对测试源码、数据及依赖的授权；来源哈希不等于许可。使用前提与验证范围见 [README](README.md)，性能改进建议保留在 [待处理议题](issues/0001%20明确cycle统计范围与耗时换算条件.md)，不得当作已实现功能。
