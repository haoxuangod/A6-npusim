---
name: a6-sim-adapter
description: 将普通 CCE .o 与原用例信息离线适配为 sim case。
---

# `.o` 到原生 case 的离线适配

| 输入合同 | 内容 |
|---|---|
| 支持输入 | 尚不是 case 的普通 `.o` 与原用例信息 |
| 配套输入 | 原入口/ABI、链接选项、grid、完整初始化文件与 oracle |
| 不适用输入 | 已有 case（包括坏 case）、只有 Python 或无原语义的 raw bin |
| 实际执行链 | 离线检查/准备 → sim 公共校验；本子 skill 不启动模型 |

仅接收 **尚不是 case** 的 `.o` 与原用例信息；生成原生文件后返回 [sim 主流程](../SKILL.md#2-在全新目录准备副本)。已有 case（包括校验失败的 case）不在本子 skill 中修补；它们直接使用 [公共校验](../../../references/sim-case-json.md)。`A6_SKILL_DIR` 始终是仓库根目录，不是本子目录。

## 前提与操作

1. 收齐入口符号、原编译目标/链接选项、host 参数类型和顺序、grid、完整初始化文件及原 oracle。`.o` 不能提供 shape、输入或数值预期；缺语义则停止取回原资料，不生成零/随机输入、不改原算法或容差。
2. 使用原工具链只读检查 `readelf -h -l -S -s -r`。`ET_REL` 按原工程完成静态链接；`ET_EXEC` 交现有 helper 检查。链接形式、原 runtime 代码搬移约定、栈需求核对及边界见 [适配规则 §1、§3](../../../references/sim-adapter.md)。helper 不链接、不修补符号，不以裸截取 `.text` 代替完整镜像验证。
3. 按同一参考的完整 queue/task JSON 示例填写原生描述；保留原参数/输入，选择已经确认的模型地址布局。共享原生字段由同一个 validator 检查；adapter 另限制 **单 chip/die、单 SQ id=0、单 AIV task、单 block、非 mix、连续 ptr64 槽、sub=0**。ELF、栈、布局与回读保护检查不因此取消。这些是适配能力限制，不是原生 case 或模型上限。
4. 按 [离线适配命令](../../../references/sim-adapter.md#4-离线适配命令) 调用 `scripts/prepare_camodel_case.py`，输出到独占全新运行目录的 `case/`；不覆写已有目录。脚本名保留以兼容原调用，只有这一份实现。输出仍是 top/queue/SQ/task/BIN/输入副本，无新配置协议或 runner。
5. 检查返回码与 `case/preparation.json`：源 SHA、ELF 镜像/入口、ptr64 参数字节、布局范围、生成文件 SHA、`case_validation` 和 `model_started:false`。文件生成后必须通过共享 `validate_case` 才写成功收据；准备失败/无收据不能运行。
6. 返回 [sim 第2步的公共校验](../SKILL.md#2-在全新目录准备副本)，显式执行 `validate_sim_case.py --case-dir "$A6_RUN/case"`。通过后仅沿该主流程完成配置确认、即时资源检查、原 `./sim` 命令与共同结果汇总；本 skill 不另给启动命令。

## 限制与验证

- `--abi ptr64` 与 `--code-position-independent` 是原用例事实的调用者声明，不是 helper 从参数字节数或机器码证明出来的语义。
- helper 要求每个指针有原初始化文件和至少一条 `ast_output_array` 回读，不接受 `output_para_array` 或无 name 参数。多任务/多 block、原生 `schm`、缺 BIN.offset 等合法差异应保留在原 case，不能为套 adapter 改写。
- 格式/布局拒绝发生在创建输出前；写盘或生成后公共校验失败可能留下不完整新目录。保存失败证据、换新目录，不复用或覆盖。
- 离线成功只证明所覆盖格式与引用通过；不代表模型执行、容量充分或数值正确。原 oracle、保护区、输入不可变检查与自然退出仍分别核验，不自动重跑。
