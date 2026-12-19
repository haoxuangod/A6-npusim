# FA 与分组 GEMM 用例

## 文件与来源

- `assets/vector_add.py`：256 个 FP32 元素加一，保持原入口。
- `assets/tests/run_fa.py`：固定小尺寸 FA 前向及反向验证。
- `assets/tests/run_gemm.py`：分组 GEMM 与 CPU FP32 真值的验证。
- `assets/tests/support.py`：运行时初始化、CPU 比较和结果记录，不修改 kernel。
- `assets/tests/sources/`：FA、分组 GEMM 和工具函数源码；`fa_all.py` 唯一适配是移除原测试数据的机器路径 fallback，要求显式 `FA_TEST_DATA_ROOT`。kernel、launcher、比较断言未改；其余两个文件保持原字节。
- `assets/tests/data/fa_case3/`：8 份 FA 输入/梯度/golden 的小尺寸切片。
- `assets/tests/provenance.json`：源码与数据来源、SHA-256、shape 及切片方式。
- `assets/tests/sim/broadcast_to_AB_007_V121_AIV/`：sim 文件加载路径的两任务原生 case 及其 `provenance.json`，无源码与数值 oracle。

## 运行命令

先按[根入口](../SKILL.md)分流：FA/GEMM 属于程序输入，默认 [npusim](../execution/npusim/SKILL.md)，仅所选环境确认缺少npusim时走 [直接 CAModel](../execution/CAModel/SKILL.md)。明确指定入口按其选项；失败不换路。每个用例使用独立进程、运行目录与缓存，不直接对 `sources/` pytest 收集全部大 shape。

- **npusim**：先完成其第2节环境/新目录、配置确认与资源预算准备，核日志保留方式。用下列复制替代可选向量示例的复制；FA 设置 `A6_USER_COMMAND='python -u run_fa.py'`，GEMM 在另一轮设置 `A6_USER_COMMAND='python -u run_gemm.py'`。随后执行该入口完整门禁、USER_APP同步保全、record及外层收据核对，不另写直接 record 命令。

```bash
cp -a "$A6_SKILL_DIR/assets/tests/." "$A6_RUN/" || exit 1
cd "$A6_RUN" || exit 1
# 本轮只选择对应原用例命令，例如FA；GEMM使用另一轮目录和缓存。
A6_USER_COMMAND='python -u run_fa.py'
```

- **直接 CAModel**：第2节复制前设置 `A6_INPUT_DIR="$A6_SKILL_DIR/assets/tests"`，保留完整本地 `support.py`、`sources/`、`data/` 布局。在该节同一bash设置 FA 的 `A6_APP_CMD=("$A6_NATIVE_PYTHON" -u run_fa.py)`，或另一轮 GEMM 的 `A6_APP_CMD=("$A6_NATIVE_PYTHON" -u run_gemm.py)`；继续完整第3节配置确认、资源预算与即时门，运行原命令并保全 stdout/stderr、退出码和模型原始产物。不要省门另写 Python 启动命令，不借 npusim 包装来验证直接路径。

第三方依赖来自选定既有 Python 环境；本地模块与数据应解析到本轮副本，不能只复制入口漏掉 utils。需显式设置的数据根按原测试合同填写，不将随附切片伪装成完整原数据集。

需要上下文复用时，先按[源码修复与原生编译](environment.md#triton-native-context)核对所用 Triton；FA import 可能查询设备属性，准备必须在导入前完成。副本中 backward 的临时处理同样只引用该环境文档，保持原参数与数值规则，不注入外置库。向量加一只是可选的独立示例，不替换用户输入。

## FA 的测试内容

- BF16，batch=2，heads=4，head_dim=32，seqlen=32。
- Q/K/V 和上游梯度 `do` 的 shape 均为 `[64,4,32]`；累计序列长度 `[0,32,64]`。
- 使用原始 `FlashAttentionFunc`，包含前向、反向预处理及融合的 dQ/dK/dV kernel；使用原来的 mask_fn=1、sparse_opt=False、scale=`1/sqrt(32)`。
- 比较 `res`、`dq`、`dk`、`dv`，每份 8192 个元素，共 32768 个元素。
- 沿用原有 BF16 golden 与 `atol=rtol=0.005`。原用例对 `dk` 的特殊规则也保留：仅一个元素超限且有序 BF16 编码距离不超过 2 时允许通过，并记录 `original_dk_exception_used`，不把它误报为全部满足常规容差。

数据来源记录于 `assets/tests/provenance.json`，原始张量 `[256,16,32]` 按原小用例的 `[:64,:4,:32]` 切片。选取前两个长度为 32 的 batch 和前四个独立 head；没有缩短单个 batch 的注意力序列，也没有截断 head_dim。输入和所有 golden 使用同样切片，随 skill 保存，不依赖机器私有目录。

这是保存的 golden 比较，不声称重新生成了 CPU FA 真值。kernel 与 forward/backward launcher 保持不变；`run_fa.py` 独立读取随附切片，不调用源码中的 `_run_fa_case`。

若直接使用原测试的 `_run_fa_case`，必须显式设置非空 `FA_TEST_DATA_ROOT`，指向自行准备的完整数据根目录，下面应有对应 `dump1_case{idx}/` 及数据文件。缺失或空值会报错；不能把随附切片集当作该原测试的完整数据集。该适配只改变数据路径选择，不改变算法、launcher 或比较断言。

`provenance.json` 的 `original` 是相对于历史来源集合的标签，不是当前仓库路径、可解析下载链接或公开授权证明。`sha256` 对应当前分发文件；`fa_all.py` 另存 `original_sha256` 和唯一适配说明，以区分来源与分发字节。原始数据哈希、切片方式、shape 和测试参数保持不变。源码及 `.pt` 输入/梯度/golden 的公开分发授权仍需维护者确认。

## GEMM 的测试内容

- 分组 M=`[5,16,30,7]`，N=K=64；A=`[58,64]`，B=`[4,64,64]`。
- CPU 上 seed=0 生成 FP16 输入，设备输出 FP32 `[58,64]`，共 3712 个元素。
- 直接调用原始 `group_gemm_split_m_triton`，保留 grid `(14,)` 和 tile `(16,32,32)`。
- 参考值调用原始 `group_gemm_split_m_high`，CPU FP32 计算每组 `A_g @ B_g.T` 后拼接。
- 使用该入口既定的 `atol=rtol=0.001` 和有限值检查。

此入口验证 Triton 计算与 CPU 参考值。原始文件中额外的 ACLNN 分组 matmul 对比仍保留在源码副本里，但本入口不调用它；不能把本入口通过写成 ACLNN 路径也验证通过。

## sim 原生 case 用例

`assets/tests/sim/broadcast_to_AB_007_V121_AIV/` 是 sim 文件加载路径（`CAMODEL_CALL_TYPE=1`）加载所需的完整 9 文件副本，不含源码、启动器或 golden。顺序为 warmup（AIC，task 0）后 broadcast_to（AIV，task 1），各 64 blocks；9 个 JSON/bin/数据文件按原字节保存，`case/` 即运行目录要用的那份。

它的准备流程是 [sim 文件加载路径](../execution/sim/SKILL.md) 第 2 节，不是上面的 FA/GEMM 复制命令：新建 `A6_RUN`，准备同包 `sim`、模型库和该包配置后，把 `case/` 复制进 `$A6_RUN/`，先通过统一 `validate_sim_case.py` 格式与引用校验，再从该目录完成同一配置确认、资源检查和 `./sim` 执行；校验失败直接停止，不转 adapter。复制命令与判定细节见该资产 README。

验收只到任务取到、两个 64-block 任务完成和 `sim` 自然退出；没有数值 oracle 和 `ast_output_array` 回读，数值未验证，不能写成算子结果正确或通用 `.o` 适配通过。该资产已实跑验证配置加载、两个任务完成与自然退出；不包含数值验证。

## 结果判定

`result.json` 保存 `numeric_pass`、逐项 `checks`、比较元素数、误差、模型库哈希及 `compiled_kernels`。这里 `checks` 是比较记录列表（FA 四项，GEMM 一项）；向量加一原示例的 `checks` 字段是计数，解析时注意区分。`comparison.pt` 保存实际结果和参考值，`process-maps.txt` 保存完整用户进程映射。

查看 `compiled_kernels` 的 `mix_mode`，并在本轮 Triton 缓存中核对相应 `.npubin`。通常 `mix` 表示混合产物、`aiv` 表示 Vector 产物，以本次实际元数据为准。若要进一步证明两侧执行，查看模型的 Cube/Vector 指令日志，不能只看元数据。

仅 `numeric_pass=true` 还不够：同时要求 `CASE_NUMERIC_PASS fa` / `CASE_NUMERIC_PASS gemm` 标志、模拟器和用户进程正常退出。FA 有多个 kernel，应按阶段、task 和指令日志判断进度，不用另一用例的宿主耗时设超时阈值。

数值通过但 SIGSEGV 仍是退出失败；即使上下文复用已生效，也应保留崩溃栈和实际库映射，不能预设根因或以历史运行替代验证。模型 Inf/NaN 输入诊断与最终输出有限是不同层面的证据；是否来自 mask 或是否影响有效数据需要单独追踪，不能仅凭精度通过认定所有诊断无害。
