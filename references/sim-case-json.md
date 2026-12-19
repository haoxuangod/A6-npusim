# sim 原生 case 格式与公共校验

仅覆盖已核的 **dav_9201 STARS 文件加载路径**（`CAMODEL_CALL_TYPE=1`、`libstars_wrapper` 的 `STARS_TEST` 消费者），不是所有 CANN/芯片/模型的通用 schema。已有原生 case 和 [adapter](../execution/sim/adapter/SKILL.md) 的产物都由 `scripts/validate_sim_case.py` 校验；单 block、连续 ptr64 槽和强制回读等适配限制不属于本合同。

## 文件图与路径基准

`sim` 从运行 cwd 的 `case/top.json` 读取 `chipN → dieN → {case_path, sq_file}`，例如 `case_path="./case/payload/"`、`sq_file="op_top.json"`。**case_path 相对 case 的父目录（运行 cwd）**，不是相对 top.json；实际执行仍是该目录下的 `./sim`，不是 `sim kernel.o`。

1. `case_path/sq_file` 是 queue 顶层；`sq:[{name,id}]` 的 name 引用同一 payload 中的 `<name>_sq.json`。
2. SQ JSON 包含 `name` 和 `tasks:[{id,name,sqe_type}]`。tasks 的 name 引用 payload 中的 `<name>_task.json`；SQ JSON 自身的 name 是标签，不必等于文件 stem。
3. task 的 BIN.name 与带 name 的参数引用均相对 **case_path 指定的 payload**，不是相对调用校验器的 cwd。task 类型与 SQ 中对应记录的 sqe_type 必须相同。
4. 引用只允许 case 内的安全相对名称；拒绝 `..`、绝对路径、反斜杠和符号链接/junction。case_path 可带一个 `./` 前缀和末尾 `/`；拒绝逃出 case 的目录。task/SQ 引用名称为简单 stem。各 SQ 列表、各 task 列表的 id 不重复；不要求 id 或参数槽连续。

## 已覆盖字段（原样检查，不补值）

| 位置 | 必填及类型 | 可选差异 |
|---|---|---|
| queue | `name` 字符串；`sq_ns_swap_buffer_addr`、`cq_base_addr`、`sq_base_addr` 地址字符串；非空 `sq` 数组（name 字符串、id 整数） | 不限制一个 SQ 或 id=0 |
| SQ | `name` 字符串；非空 `tasks` 数组（id 整数、name 字符串、sqe_type） | 已知 AIC/AIV task 类型，不强制单任务 |
| task | `sqe_type` 为 AIC/AIV；`block_dim` 为正整数；`mix`、`ratio`、`group_dim`、`group_slice`、`loose` 与四个 `aic/aiv_icache/dcache_prefetch_cnt` 为非负整数；`stack_phy_base`、`hbm_para_addr` 地址字符串 | `schem` / 历史原生 `schm` 至少一个，存在者须为整数；`die_friendly`、`pi_mix` 为整数，不改写旧拼写 |
| BIN | `addr` 地址字符串、`name` 已存在且非空的 raw BIN 文件 | `offset` 可缺省；存在时为地址格式字符串且在文件范围内，不补零 |
| `input_para_array` | 数组；每项 `addr` 地址字符串、`para_offset` 非负整数 | `name` 可缺省；存在时必须指向真实输入文件。`sub`、`para_type`、`size` 若存在为非负整数，size 单位字节；参数槽可非连续 |
| `output_para_array` | 可缺省；存在时为数组，项类型同原生输入参数 | 参与参数构造，不等于回读。带 name 的项按当前数据加载引用检查；无 name 不凭空生成初始化 |
| `ast_output_array` | 可缺省；存在时为数组，每项 `addr,name,size` | size 是正的**字符串字节数**；name 是完成时生成的回读路径，不要求文件预先存在，不创建目录 |

地址、BIN.offset、ast size 使用十进制或小写 `0x` 前缀十六进制字符串，范围为 uint64；计数/id/参数字段使用 uint32 JSON 整数（bool、浮点数不当整数）。检查 JSON 语法、重复键、非有限 token、已覆盖字段的缺失与类型错误。原生 case 的未知扩展字段保留原字节，在 `unchecked_fields` 中逐项列文件、字段和 `not_validated`，不猜其类型、路径或语义，也不自动转 adapter；扩展中的合法 JSON 数值不因浮点表示范围而拒绝。adapter 输入仍按其已声明子集严格拒绝未知字段。

仓库 [双任务原生资产](../assets/tests/sim/broadcast_to_AB_007_V121_AIV/README.md) 包括 AIC/AIV 各64 blocks、schm、无 BIN.offset、无 name 参数、output_para_array、非连续 input 槽且没有 ast_output_array。校验不会为适配到窄子集而改变这些字节。

## 唯一公共校验

通过 `terminal` 运行（Python 标准库；不加载 SDK/模型）：

```bash
python -B "$A6_SKILL_DIR/scripts/validate_sim_case.py" \
    --case-dir "$A6_RUN/case" || exit 1
```

API 为 `validate_case(case_dir: Path) -> dict`，失败抛 `ValueError` 或文件访问错误；CLI 成功返回0并输出 JSON，失败返回2并报告文件/字段位置。输入目录须命名为 `case`；不写入 case，不创建 preparation，不调用 adapter、不启动模型。

收据列 SQ 数、逐任务的 chip/die/SQ/id/类型/block 数、已读 JSON、BIN 和带 name 输入的字节数/SHA、回读声明。`validation_scope=covered_fields_and_references_only` 与 `unchecked_fields` 明确覆盖边界，不是完整 schema 认证。`numerical_verified:false` 始终单列；缺 oracle、无 ast 回读不阻断原生格式检查。带 name 的初始化文件必须存在；无 name 参数只检查描述类型，不能称其数据已初始化；参数声明的 size 与实际文件长度关系未核实，不据此宣称加载范围正确。

通过仅代表**已覆盖的当前格式与引用**；不是数值 oracle、调度/别名正确性、地址映射或内存容量证明，也不是其它模型兼容性保证。保持输入目录独占，冻结源/副本 SHA；公共校验后由 [sim 主流程](../execution/sim/SKILL.md) 继续同一配置确认、启动前再校验、即时资源门、运行和结果判读。已有 case 的任何错误都直接停止，不自动调用 adapter 修补。
