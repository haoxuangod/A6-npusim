---
name: a6-configuration
description: Use when A6 model configuration needs confirmation.
---

# 配置确认：先输入归一，再环境适配

用于三条入口首次运行、用户改参数/给文件、换模型或换执行环境。只准备本轮独立配置，不修改用户原文件、SDK、全局配置或运行算法；配置合法、环境适配、此刻能启动是三个结论。

## 1. 输入归一（尚不按CPU裁剪）

先核对本包消费者、模型版本、默认配置路径/字段、优先级及独立配置传入方式；记录源码/帮助证据。无法确认读取方式就暂停，不以“先跑看是否生效”替代前置核对。

| 输入 | 基础配置与覆盖 | 必须保留的来源/意图 |
|---|---|---|
| 未提配置 | 读取该模型默认，然后进入自动适配 | `origin=default`；原默认值与推荐值分列，自动选择不算用户明确指定 |
| 明确参数 | 在模型默认上覆盖已确认的参数 | `origin=explicit`；用户原值、覆盖字段、来源与理由 |
| 给配置文件 | 严格解析，在独立目录复制，保留所有其他字段 | `origin=file`；源路径/SHA、原字段及用户意图；不能反向写原文件 |

- 空线程变量表示未指定；旧本机模板中的非空值不自动代表本轮用户明确选择。先核来源，无法判定时澄清一次，不把旧默认当意图。
- 同时给文件与参数且同字段冲突：列出两值，请用户选优先值；无冲突则在副本合并，逐字段记来源。
- 检查可读性、格式、重复键、字段类型、模型支持范围与明显离谱值。线程须为正整数，布尔/浮点/字符串不是JSON整数。未知格式/字段语义交当前消费者核对，不能因helper能解析就宣称支持。
- 明显脱离模型/用途的请求应拒绝进入执行：如千级线程却没有该模型支持和用途证明，先给拒绝理由及可选合理值；**不是所有模型最大999**。有可核实的特殊用途时重新判断。
- 合法线程16但环境仅8 CPU，是第二阶段不适配，不是格式非法。格式/模型支持未通过时不进入环境推荐，更不启动模型。

完成证据：输入类别、原始值、源配置SHA、支持合同证据、合法性结论，写入本轮配置决策记录。

## 2. 环境适配（不等于资源准入）

在实际执行环境核对有效CPU：在线CPU、进程affinity、cpuset、cgroup CPU quota及执行服务限额取约束后的容量，不能把宿主总逻辑CPU直接当guest预算。WSL同时核对宿主逻辑CPU与保留量，不修改`.wslconfig`或服务准入。能力未知就暂停。

任务由现有服务管理且其已声明线程预算/宿主保留策略时优先采用；本机独立运行或服务未声明时，采用**本skill选择的保守策略（非用户指定阈值、非模型硬上限、非性能结论）**：有效CPU容量向下取整为C；Linux保留`ceil(C/8)`，WSL保留`ceil(C/4)`给宿主/其他工作，线程预算为`max(1, C-保留量)`。WSL还取宿主扣除同一比例保留后的预算与guest预算的较小者；C不足1或保留无余地时交现有服务或本机环境维护者确认，不声称已有余量。计算使用工具并记录C、保留量、策略来源。

这里的**保留比例只给出默认推荐线程，不是硬件容量上限**：硬容量是已核实guest有效CPU与WSL宿主逻辑CPU的较小者；合法的显式线程数超过保留比例推荐但不超过硬容量时，是本轮用户选择，不称“硬件不适配”，也不强制改小。

- 未指定：在模型合法值中选择不超过预算的值；默认已适合则保留，否则自动推荐并采用，无需询问。不是所有WSL固定4或16线程。
- 明确参数/文件且环境适合：保持用户值，不因默认建议不同强制改小。
- 明确参数/文件不适合：仅当超过**已核实硬容量**（guest/宿主有效CPU较小者）时才算硬件不适配，给出原值、有效容量、原因、推荐值，请用户选择“改为某合法适配值”或“采用推荐值”；选择前不生成可启动配置，不静默裁剪。用户坚持不适配值仍不启动。
- 用户改值后重新做合法性与环境适配；选推荐值也不能绕过[资源检查](../resources/SKILL.md)。当前busy由第三阶段即时检查，不以环境适配结论永久放行。
- 资源门因**当前CPU负载**返回`needs_cpu_choice`（exit 3）时，向用户提供“本次推荐值”与“保持原值”二选一：选推荐值就在**新的独立配置目录**按该线程生成配置，并记录初次建议值与用户答复来源，原配置目录/收据不覆盖；选原值则保留原线程，重新采样仍检查全部硬限制，但不因同类CPU忙条件重复追问。helper只判定，不隐式改配置。

## 3. 固化独立最终配置

已确认消费者读取JSON `sysconf.esl_top_thread_cnt`时，使用[机械helper](../scripts/prepare_model_config.py)。它不做模型语义审查或自动推荐，不覆盖已有输出目录；只修改该字段，其他字段值保持，JSON排版可能改变。非该格式保留原文件，按当前消费者合同在私有副本操作并生成同等来源收据，不强行转换。

在`terminal`执行下例。先完成两阶段并将结果赋给表中变量（这是本轮输入，不是机器通用默认）：

| 变量 | 来源 |
|---|---|
| `A6_SKILL_DIR`、`A6_RUN` | 已定位的skill根目录、本轮独立运行目录，均为绝对路径 |
| `A6_CONFIG_SOURCE` | 未指定/明确参数取已核对模型默认；给文件取用户原文件 |
| `A6_CONFIG_ORIGIN` | `default`、`explicit`或`file`，按第一阶段确定 |
| `A6_SELECTED_THREADS` | 第二阶段最终适配值 |
| `A6_REQUESTED_THREADS` | explicit时必填用户原值；file叠加参数时也填；否则留空 |
| `A6_CONFIG_REASON` | 决策理由及证据；显式改动附用户选择记录位置 |
| `A6_CONFIRMED_CHANGE` | 仅收到用户改值/冲突选择后设`1`，默认不设 |
| `A6_EFFECTIVE_CPUS` | 已核对执行范围的整数CPU容量；供资源门复核 |

```bash
: "${A6_SKILL_DIR:?指定skill根目录}" "${A6_RUN:?指定独立运行目录}"
: "${A6_CONFIG_SOURCE:?指定已核对的源配置}" "${A6_CONFIG_ORIGIN:?指定来源}"
: "${A6_SELECTED_THREADS:?填入适配值}" "${A6_CONFIG_REASON:?记录决策理由}"
: "${A6_EFFECTIVE_CPUS:?核对有效CPU容量}"
A6_CONFIG_ARGS=()
case "$A6_CONFIG_ORIGIN" in
  explicit) : "${A6_REQUESTED_THREADS:?保留用户原线程值}"
            A6_CONFIG_ARGS+=(--requested-threads "$A6_REQUESTED_THREADS") ;;
  file) if [[ -n "${A6_REQUESTED_THREADS:-}" ]]; then
          A6_CONFIG_ARGS+=(--requested-threads "$A6_REQUESTED_THREADS")
        fi ;;
  default) ;;
  *) exit 1 ;;
esac
if [[ "${A6_CONFIRMED_CHANGE:-0}" == 1 ]]; then
    A6_CONFIG_ARGS+=(--confirmed-change)
fi
python -B "$A6_SKILL_DIR/scripts/prepare_model_config.py" \
    --source "$A6_CONFIG_SOURCE" --output-dir "$A6_RUN/configuration" \
    --origin "$A6_CONFIG_ORIGIN" --threads "$A6_SELECTED_THREADS" \
    --reason "$A6_CONFIG_REASON" "${A6_CONFIG_ARGS[@]}" || exit 1
MODEL_CONFIG="$A6_RUN/configuration/model.json"
A6_FINAL_THREADS="$A6_SELECTED_THREADS"
export MODEL_CONFIG A6_FINAL_THREADS A6_EFFECTIVE_CPUS
```

如果后续改配置，创建新配置目录/收据并更新最终路径，不覆盖旧轮记录；重新适配、重新即时采样。副本与收据不是已生效证明。

## 4. 三入口交付与实际核验

向[npusim 程序运行路径](../execution/npusim/SKILL.md)、[直接 CAModel](../execution/CAModel/SKILL.md)或[sim 文件加载路径](../execution/sim/SKILL.md)交付同一`MODEL_CONFIG`绝对路径、SHA、`A6_FINAL_THREADS`及来源记录；消费者确实支持时设置`CAMODEL_CONFIG_PATH`。npusim当前runtime复制父环境也不代表模型必读该变量：仍核对本包实现、环境优先级、最终子进程配置路径和SHA，不把单独export当加载证明。不支持该变量的版本，必须先核实另一种隔离传参方式并改写入口相应传参，无法证明就暂停。

启动后按[共同性能流程](../references/cycle-performance.md)取本轮加载日志、`Override esl_top_thread_cnt`或该版等价证据、用户进程maps及模型SO哈希。结果必列：期望/最终/实际值、源/副本SHA、来源与是否匹配。只有export4却日志32时报告未生效，不标成功、不为补证据重跑。关键字段加载证据缺失时为未知，不用“配置文件已写好”代替验证。
