# CCE / native 预热门（执行前必经）

凡 CCE、自写原生 launch（含脚本间接启动、显式路径及仅 case/对象）先做此步，不能因未请求性能而省略。按原合同分流，不新设输入类型，不改变 PV/CA、资源门或 Triton。对每个目标和指标单独做：

```bash
python3 -B "$A6_SKILL_DIR/scripts/cce_warmup.py" check --purpose performance --warmup auto --scope launch "$CASE_DIR" > "$A6_RUN/warmup-check.json"
```

`launch` 为整个 kernel；内部操作窗口用 `window`，明确冷启动用 `cold`。只读，目录只查顶层及同级 common，补传实际依赖路径，同一次只给同一用例；缺源码也记录 unknown。不执行/导入用户代码。退出 0 仅表示扫描完成。Agent 必须核对路径、行号和执行语义：

- 查原 argv、shell/环境覆盖、有效配置和构建生成常量；沿实际入口查 Host 同一目标、形状、参数、流、次数、同步与计时起止；对照设备循环体、屏障、计数、统计丢弃和剩余样本。多目标分开，不能把初始化、不同 case、注释、变量、未走分支或普通循环当预热。
- `internal` 是窗口候选；`host_pair` 仅是静态线索，`host` 仅表示已按 entry 人工确认。例：bench::iterations=4、每轮同操作及 ALL 屏障、统计 windows 丢首 1 留 3，仅内部窗口已预热，不证明整次 launch 已热。Host 先同参下发并同步、后开计时再正式下发才可判对应 Host 预热。确认已热不重复；明确冷启动保留原调用，不叠加，原有预热冲突先说明。
- `check` 和 `plan` 传同一组 `--purpose accuracy|performance|both|unspecified`、`--warmup auto|on|off`、`--scope launch|window|cold`。目的默认 unspecified，意愿默认 auto；check 必传范围，plan 默认 launch。示例仅适用于明确独立性能请求。禁止把参数传给原程序、修改模拟器配置或用于 Triton、sim 文件加载。
- 逐 entry 向用户转述 `warnings`、`reason`、`review_hint` 和 `question`。`original` 保持原调用，`wait` 无答复就停，`review` 进入安全审查；`eligible` 仅说明可申请审批，不是授权。脚本不读 stdin。

| 情形 | 处理 |
|---|---|
| accuracy / both | 不注入；both 报性能限制，另跑性能须独立决策 |
| cold | 不注入；已有或疑似预热先停问，不能直接报冷态 |
| 同范围已热 | 保留原生预热；on 不叠加，off 也不删除 |
| off | 禁止额外注入；性能冷或未知注明风险 |
| 目的未明且可能注入 / 疑似已有 | 先问目的或核实分支，on 不越过 |
| window / 无可拦截 Host / 不可安全重放 | 不注入，不改 case；边界不明不报稳态 |
| 独立性能 launch 未热 | auto 问“未识别到有效预热，性能可能不准确，是否注入预热？”拒绝转 off；on 表达明确意愿，不再问是否注入。两者都须核实安全并显式审批 |

- 保存 `warmup-decision.json`：目标名/原命令、输入与源码哈希、范围、证据位置/判定、实际答复、重复写安全审查、是否启用和原因。用户同意不等于安全；不安全停止说明。工具不代替人工授权。

多处下发（`repeated_launch=true`）不等于已热，也不能因 `sizeof(args)` 等嵌套参数未匹配 `host_pair` 就判未热。独立性能请求注入或检查冷态时，未消歧按 `unknown/wait` 处理，不能审批。逐 entry 核实所有疑点；例如确认 A 实际未走内部预热分支时，`check --scope cold --purpose performance --target A --confirmed-unwarmed 'A:disabled branch'` 保留 `internal_window` 和原始证据，但 A 按 `original` 执行，不再报告该候选冲突。此确认不适用于 B，不覆盖已确认预热，也不允许冷态注入。

## 仅同意且已证明可重复覆盖写

仅 Linux 模拟器、直接动态链接的原生 ELF、主线程、唯一函数名、固定单流/形状/参数语义、无额外副作用、独立输出且完整覆盖。核实实际 host 动态符号及同包导出、真实加载路径、参数有效期、配置只读、额外任务与 oracle/解析器兼容。拒绝原地、别名、累加、随机/状态、未知、图捕获、间接查符号、静态/私有绑定、并发、同名异核、变化输入布局。不可对整个 shell、npusim、服务、编译器或 sim 设置预加载。不得借此换路。

在配置与资源门前用同包头、系统 libcrypto 构建。`check` 是只读初筛，`plan` 重新按目标预检并绑定本轮启动；仅整 launch 可选择注入。`check --target` 仅标记待核实的运行时 entry，不按源码变量名匹配。无论是否指定目标，发现疑似 Host 配对时先读 `review_hint`，核实调用者、实际分支、句柄绑定和计时边界；不能确认时保持 `unknown/wait` 并询问。共用函数里 A 走预热分支不证明 B 也走。人工确认已热时直接保留原调用；如需留档，在 plan 的 `--` 前加 `--confirmed-host 'A:已核实 run(fA,true) 同步后才计时'`，依据随计划保留。如核实 B 未热，传 `--confirmed-unwarmed 'B:已核实 run(fB,false) 未走预热分支'`，check 同时传 `--target B`。两种确认均需逐 entry 提供依据，不得重复或互相冲突，不能替代安全审查。任一目标 eligible=false 的整份计划禁止 approve，即使传 --yes 也不例外；仅为其余待预热目标另建计划并重新取得明确同意。旧版计划需重新生成。

```bash
w=(python3 -B "$A6_SKILL_DIR/scripts/cce_warmup.py")
g++ -std=c++17 -O2 -Wall -Wextra -Werror -fPIC -shared -pthread -I"$CANN_ROOT/include" "$A6_SKILL_DIR/scripts/cce_warmup.cpp" -ldl -lcrypto -o "$A6_RUN/warmup.so"
# 在最终 cwd 下，按实际清单重复 --source/--input/--target，目标格式 entry:blocks:API:ELF
"${w[@]}" plan --purpose performance --warmup auto --scope launch --source host.cpp --source kernel.cpp --input source.bin --library "$A6_RUN/warmup.so" --target transfer_probe:1:aclrtLaunchKernelWithConfig:kernel.o -- "${A6_APP_CMD[@]}" > "$A6_RUN/check.json"
# 读 check.json，auto 等待用户明确答复，on 不重复询问意愿；只在同意且安全审查通过后写决策，REVIEW 为可重复覆盖写依据
"${w[@]}" approve "$A6_RUN/check.json" --yes --safe-overwrite "$REVIEW" > "$A6_RUN/warmup-decision.json"
# 仅在资源门通过后替换唯一一次原启动，不额外跑
"${w[@]}" inject "$A6_RUN/warmup-decision.json" -- "${A6_APP_CMD[@]}"
```

每步非零停止。列齐实际 Host、设备源、脚本、配置和输入（至少各有源码和输入文件），只用受信、只读且执行中不变的文件和运行目录。首参数不含 `/` 时按当时的 PATH 用 `shutil.which` 查找，找不到即停止，不回退到 cwd 同名文件；含 `/` 时按原路径解析（显式当前目录用 `./bench`）。plan、approve、inject 均复核 Host 解析路径与 SHA256，任一漂移均拒绝；`execve` 使用核实后的路径，保留原 argv（包括 argv[0]）。计划绑定 cwd、完整 argv、Host、hook、输入源码及目标 ELF SHA256；决策引用计划哈希并复核目标和安全声明。不是签名认证，不能防恶意重签、并发替换或补查漏列依赖。另存用户原答复、审查依据和构建命令。只支持 `aclrtBinaryLoadFromData` 直接加载不变 ELF 字节 → `aclrtBinaryGetFunction` → 已绑定句柄；卸载即失效。未知句柄、冲突、首次前 SHA/API/block 不符均拒绝。目标从绑定到卸载限主线程串行、禁止并发卸载或跨线程传递参数；独立已绑定非目标可由辅助线程提交。同步失败不发正式，shim 自有缓冲故意保留到进程结束，外部指针与配置生命周期仍由 Host 保证。

直接 CAModel 只在最终 A6_APP_CMD 执行行前加此前缀；保持原 argv.nul，另存包装命令。npusim 仅当 USER_APP 支持在实际 Host 处保留该调用和进程树时使用，否则停止询问。外层 PID/退出码是监督器，实际 Host PID/退出码见 stderr，运行中从子进程核 maps。保留完整 stderr 和选择记录。失败不自动重试。

每个目标首次命中同流额外一次→同步→正式一次，后续原次数不变。WithConfig 只支持连续 Init/Append/Finalize；记录 append 字节，按 SDK 尺寸用独立 InitByUserMem 重建，保留到同步，原 opaque 句柄只给正式调用。禁止 placeholder、更新、同句柄交错、reserve、自管句柄和未验证 ABI；LaunchKernel/V2 用只读字节，WithHostArgs 仅无占位的普通参数副本。异常或捕获状态不明拒绝。预热/同步失败不下发正式，原错误返回。目标未命中、库加载失败或证据不全不能报成功（Host 成功但缺证返回 125）；Host 非零优先保留。核 `hit`、`warm_rc`、`sync_rc`、`formal_rc`、`failed` 与实际 trace、数值及退出；formal 成功只表示下发。Host 墙钟包含注入，不能作稳态。
