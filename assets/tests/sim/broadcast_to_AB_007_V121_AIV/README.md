# sim 原生 case 示例：broadcast_to (AIV)

`case/` 是 CANN 包内 `sim` 直接加载的完整 case 副本，只含模型读取的 9 个文件：`top.json` → `op_top.json` → `op_sq.json` → `warmup_task.json`、`op_task.json`，以及这两个任务引用的 `warmup.bin`、`dyn_op_broadcast_to_AB_007_V121_AIV.bin` 和 `data/` 下两份输入/切分数据。相对布局与源一致，字段、地址、block 数、初始化文件按原字节保留。

任务顺序是 warmup（AIC，task 0）后 broadcast_to（AIV，task 1），各 64 blocks；对应 `CAMODEL_CALL_TYPE=1` 的 dav_9201 STARS 文件加载入口。

## 使用

本资产不自带启动器、调度或运行框架。先按 [sim 文件加载路径](../../../../execution/sim/SKILL.md) 第 2 节创建全新运行目录，准备同包 `sim`、模型库和该模型实际需要的成套配置副本，再把本 `case/` 复制进去：

```bash
A6_SKILL_DIR=/path/to/A6-npusim
cp -a "$A6_SKILL_DIR/assets/tests/sim/broadcast_to_AB_007_V121_AIV/case" "$A6_RUN/" || exit 1
test -f "$A6_RUN/case/top.json" && test -f "$A6_RUN/case/payload/op_top.json" || exit 1
```

随后回到同一入口，完成同一份配置确认、即时资源检查和 `./sim` 执行，再按该方法读日志与结果。从 `$A6_RUN` 启动，不进入 `case/payload/`，不把 raw bin 作为 `sim` 参数。模型库、线程数与核频率属于所选用 CANN 包和本轮配置，不在本资产内。

## 验收范围

- 覆盖：两个任务按序取到、各 64 blocks 的任务完成，`sim` 自然退出并给出该版本的完成标记。
- 不覆盖：本资产不含数值 oracle，也没有 `ast_output_array` 回读，输出数值未验证；不据此声明算子结果正确，也不作为通用 `.o` 适配测试。
- 任务 JSON 保留原字段名 `schm`（离线 helper 生成路径写作 `schem`）；本次不改名，该版本消费者是否读取以运行日志为准。

逐文件 SHA 与来源见 [provenance.json](provenance.json)。本资产已实跑验证配置加载、两个任务各 64 blocks 完成与自然退出；数值未验证。
