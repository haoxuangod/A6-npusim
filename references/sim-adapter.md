# sim adapter：`.o` 离线适配规则

适用于已核的 **dav_9201 STARS 文件加载路径**（`CAMODEL_CALL_TYPE=1`、`libstars_wrapper` 的 `STARS_TEST` 消费者），不是所有 CANN/芯片/模型版本的统一 schema。正常使用不需要重新反汇编：按下列字段与原用例合同填写，再由 helper 校验；只有目标加载器不同或超出覆盖范围时，才回到该包自己的格式/host 路线。

本文属于 [adapter 子 skill](../execution/sim/adapter/SKILL.md)，只描述普通 `.o` 的准备范围。已有 case 直接进入 [公共原生格式校验](sim-case-json.md)，包括无回读、多任务和多 block 的已知原生形式；校验失败停止，不能回退到 adapter。

## 1. 普通 `.o` 需要什么

先取得原用例的入口符号、目标架构、调用参数的**类型与顺序**、grid、输入/目标初始化文件、原编译/加载方式以及原校验器。`.o` 不提供原始输入、shape 或 oracle，参数字节数也不能证明参数全是指针。缺少这些语义时向原 host/用例取回，不造零或随机输入、不修改原算法或容差。原 host 若用 ACL 动态分配，无须补造固定队列/栈地址；文件加载模式的布局按 §3 选择。

使用 `terminal` 调原工具链的 `readelf -h -l -S -s -r`（或同包等价工具）看实际 ELF 类型，不按 `.o` 后缀判断：

- `ET_REL`：先用原 CCE 工具链、原所需库和链接选项完成静态链接。helper 不链接、不修补符号、不处理重定位。
- `ET_EXEC`：可交 helper 检查。它抽取完整负载，不把 ELF 头或符号表当作 raw BIN。
- 动态文件、未解析符号、多段/额外分配节、BSS：首版拒绝，沿原加载器或补充独立支持，不能随意 `objcopy -j .text` 丢掉其它数据。

当原工程确认使用 CCE `aicorelinux`、零基址纯文本镜像且无需其它库时，链接形式为：

```bash
"$CCE_LD" -m aicorelinux -Ttext=0 -static -e "$ENTRY" \
    -o "$LINKED_ELF" "$RELOCATABLE_O"
```

`CCE_LD` 指同一工具链的 `ld.lld`；变量由原编译流程提供。需要其它库/链接脚本的用例应保留原命令，不把这个简式当作通用链接器。

### 可搬移性：核对原加载方式，不要求另写“PIC证明”

当前普通 CCE AIV 产物若原本交给 `aclrtBinaryLoadFromData/File`（VECTOR_CORE magic）加载，代码基址由 runtime 分配，不由 host 固定。已核的同包 `libruntime_camodel.so` 路径是 `ElfProgram::LoadExtract` 从 ELF 的 text_offset/text_size **原样复制文本**，`Module::Load` 分配设备代码空间并复制，`Module::GetFunction` 返回 **分配基址 + Kernel::Offset_**。因此，对这个原 runtime 接口合法的纯文本产物，文件加载器使用 `BIN.addr + offset` 正是在复用该加载约定，不需要每个用户重新反汇编。

按以下顺序离线核对并保存输出（不运行 host/模型）：

1. 查看原编译命令/构建日志，确认 CCE 的目标是所选 AIV 架构，保留原选项；查看原 host 的 `aclrtBinaryLoadFromData/File`、VECTOR_CORE magic、`aclrtBinaryGetFunction` 和参数追加处，确认没有自定义固定地址加载/二进制修补。`readelf -p .comment "$RELOCATABLE_O"` 可辅助认编译器，但不能代替构建日志中的 target。
2. 用上面的原工具链链接；执行 `readelf -h -l -S -s -r "$LINKED_ELF"`，由下列 helper 边界检查完整纯文本负载与入口，不自行截断 ELF。也可用 `nm -D -C "$MODEL_DIR/libruntime_camodel.so"` 核对上述三个函数名，确认正在使用这一已核路径；符号名存在本身不是陌生版本的语义证明。
3. 满足原编译/加载约定及 helper 边界后传 `--code-position-independent`，收据记录该选择。它不是额外认证开关，也不检查指令语义。**无重定位项本身不证明 PIC**；手写绝对代码地址、修改过的链接脚本、非原 runtime 产物仍需查原实现，不能仅勾选开关过关。无需为普通合法 runtime 产物另加 `-fPIC` 或改原算法。

### helper 的窄边界（不是模型能力上限）

`scripts/prepare_camodel_case.py` 仅支持：一个 chip/die、一个 SQ id=0、一个 AIV task、一个 block、非 mix、连续 `ptr64` 参数槽（1..64）、`sub=0`。ELF 为 little-endian ELF64、CCE machine `0x1029`、静态 `ET_EXEC`；唯一 RX `PT_LOAD` 与零基址 `.text` 完全一致，无 BSS/其它分配节/动态依赖/重定位/未定义全局或弱符号；入口必须是唯一的 `STT_FUNC`，等于 ELF entry、4字节对齐、size>0，整个函数范围在文本内。`__CCE_KernelArgSize` 必须是单个4字节元数据，值等于槽数乘8。镜像长度、入口偏移、符号名和参数数量均从输入取得，不固定用例尺寸。每份输入必须非空且不超过 `0x7fffffff` 字节。

子参数、多核/多任务和别名缓冲区等可识别的越界形式会被拒绝；helper **不能从参数字节数识别 scalar 或混合 ABI**。`--abi ptr64` 必须符合原声明/host，不能为 scalar 槽补一个占位输入把它伪装成指针。含 scalar 的调用不在本适配范围，沿原加载器处理。模型本身存在更多字段和执行模式，本文未验证的形式不冒充已支持。

## 2. 适配器使用的原生字段子集

从运行 cwd 读取 `case/top.json`，其结构为 `chip0 → die0 → {case_path, sq_file}`。helper 生成 `case_path="./case/payload/"`、`sq_file="op_top.json"`。因此必须从 **case 的父目录** 启动原 `sim`；不是 `sim kernel.o`，也不是在 payload 目录启动。

`payload/op_top.json` 是原生 queue 顶层：`sq` 中的 `name` 对应 `<name>_sq.json`；该文件 `tasks` 中的 `name` 对应 `<name>_task.json`。helper 保留 queue 字段，生成单任务 SQ 包装（`id:0`、`sqe_type:"AIV"`），不要求用户找历史模板。字段依据为当前 `STARS_TEST::parse_sq_info` / `parse_sqe_info` / `construct_aic_sqe` 消费路径。

| 字段 | 格式与含义 | 填写来源 |
|---|---|---|
| queue `sq_ns_swap_buffer_addr`、`sq_base_addr`、`cq_base_addr` | 地址字符串；交换缓冲、提交队列、完成队列的基址 | §3 的 STARS 协议尺寸与操作者选择的隔离布局，不是 ACL 指针 |
| queue `name`、`sq:[{name,id}]` | 名称字符串、整数 id；helper 只包装单 SQ id=0 | 原生队列合同 |
| task `sqe_type`、`block_dim`、`mix` | `"AIV"`、整数 block 数、mix 模式；helper 为1 block、mix=0 | 原 kernel 类型、原 launch grid |
| `stack_phy_base`、`hbm_para_addr` | 栈物理基址、参数块地址，均为字符串 | §3 的模型栈模式与操作者选择的GM布局 |
| `schem`、`ratio` | 整数调度字段；非 mix 示例均为0 | adapter 要求 **schem**；公共原生校验另接受资产中的 schm，不改写原 case |
| `group_dim`、`group_slice`、`loose` | 整数分组字段；helper 子集均为1 | 单 block AIV 原生调度合同 |
| `aic_icache_prefetch_cnt`、`aiv_icache_prefetch_cnt`、`aic_dcache_prefetch_cnt`、`aiv_dcache_prefetch_cnt` | 显式非负整数；不在适配中替换 | 当前模型支持的原预取设置；示例不是自动调优 |
| `BIN:{addr,name,offset}` | raw 镜像写到 addr，执行入口为 **addr+offset**；地址/偏移均为字符串 | helper 替换 name 为 kernel.bin、offset 为 ELF entry 相对镜像的偏移，保留 addr |
| `input_para_array` 的 `addr,name,para_offset,sub` | addr 为指针值，同时是文件加载基址；name 为初始化文件；para_offset 是**8字节槽序号**，不是字节偏移；sub=0 选主参数区 | 原 host 参数顺序与数据；模型将addr写入ptr64槽，并把文件原始字节写到addr |
| `ast_output_array` 的 `addr,name,size` | helper **必填且至少一条回读**；完成后直接读回指定内存；**size 是字符串字节数**，如 `"0x100"` 或 `"256"` | 原 oracle 需要的完整输出、保护区、输入不可变区等；只看cycle也不能省略此数组 |

原生消费者的 `output_para_array` 参与参数构造，**不是**仅仅把结果落盘的同义字段；而 **helper 不接受该键**。本子集的输出指针列在 `input_para_array` 并提供原初始化文件，再用 `ast_output_array` 读回已有缓冲区；不能用 ast 凭空添加一个参数。其它输出参数形式走原加载器。原用例确实要求零初始化时，也必须来自原输入生成流程的文件。helper 不生成初始化数据或 expected 结果。

当前回读链为 `ast_output_array → DUMP_INFO → is_task_finish → dump_data → write_bin/directRead`。回读文件是模型完成时产生的，不是准备阶段产物；准备时只有空的 `payload/readback/`。参数/代码回读可以另外加入 ast 数组，范围须位于参数块/镜像内，参数期望字节见准备收据，镜像字节数见其 `elf.image_bytes`。

地址、BIN.offset 和回读size统一用十进制或小写 `0x` 前缀的十六进制**字符串**；计数、id、para_offset、sub用JSON整数。helper 拒绝负数、浮点、bool冒充整数、溢出、重复键和未知字段；不猜数字单位，不把不支持的字段静默丢弃。

## 3. 完整 queue/task 示例与地址来源

用 `write_file` 在自己的 `CASE_INPUT` 目录保存以下 `queue.json` 和 `task.json`。以下是**两指针用例的可修改示意**：每份数据恰好256字节，仅当原用例确实如此才原样用。其它大小/参数数量/保护区按原 host 填写；读回长度覆盖原校验器需要的整个缓冲区。文件来自原用例，不由示例生成。

`queue.json`：

```json
{
  "name": "sq_top",
  "sq_ns_swap_buffer_addr": "0x9000000040",
  "sq_base_addr": "0x9000001000",
  "cq_base_addr": "0x9000030000",
  "sq": [{"name": "op", "id": 0}]
}
```

`task.json`：

```json
{
  "sqe_type": "AIV",
  "block_dim": 1,
  "mix": 0,
  "stack_phy_base": "0x9020000000",
  "hbm_para_addr": "0x9050000000",
  "schem": 0,
  "ratio": 0,
  "aic_icache_prefetch_cnt": 0,
  "aiv_icache_prefetch_cnt": 32,
  "aic_dcache_prefetch_cnt": 1,
  "aiv_dcache_prefetch_cnt": 1,
  "group_dim": 1,
  "group_slice": 1,
  "loose": 1,
  "BIN": {"addr": "0x9040000000", "name": "kernel.bin", "offset": "0x0"},
  "input_para_array": [
    {"addr": "0x9060000000", "name": "source.bin", "para_offset": 0, "sub": 0},
    {"addr": "0x9060001000", "name": "destination-init.bin", "para_offset": 1, "sub": 0}
  ],
  "ast_output_array": [
    {"addr": "0x9060000000", "name": "readback/source-after.bin", "size": "0x100"},
    {"addr": "0x9060001000", "name": "readback/actual.bin", "size": "0x100"}
  ]
}
```

### 参考布局的依据与范围

以下依据是当前模型/协议的规则，不是原 ACL host 的固定地址。`MODEL_DIR` 指所选 `dav_9201/camodel` 包目录；只读核对这些文件，不修改 SDK：

| 性质 | 稳定来源与当前规则 | 如何用于此例 |
|---|---|---|
| 模型地址窗口 | `parameter_0/CubeSmmu.csv` 的 DATA(from ST) 行覆盖 `0x9000000000..0x97bfffffff`；`parameter_0/msd.cfg` 的 base/size 列表中相应窗为 `0x9000000000 + 0x780000000`，enable对应位打开 | 从中**选择** `[0x9000000000,0x9100000000)`，不是要求原host曾分到此区 |
| SQ/swap协议 | `libstars_wrapper` 的 `STARS_TEST::init_swapbuf` 写128字节swap记录，swap按SQ id乘512字节寻址；`construct_aic_sqe` 按SQ id乘`0x20000`、任务序号乘64字节写SQE | id=0，swap起点保留512字节；SQ保留`0x20000`字节，足够2048个64字节槽，helper仍只产生一个任务 |
| CQ协议 | `libstars` 的 `STARS_SQ::cq_update` 按32字节步幅写CQE，`init_swapbuf` 配置SQ/CQ深度为2048 | CQ保留`0x10000`字节；SQ/CQ不能仅基址不同而完整区域重叠 |
| 模型栈模式 | `etc/davidV121_cloud_config.toml` 的 `[SCALAR_Buf].stack_phy_base_config=0`；`ScalarPV::get_su_stack_phy_base` 此分支读SPR，不用该TOML中固定stack_phy_base | task选择一个隔离的栈物理基址；不要把TOML中的另一路固定值抄入task |
| 普通标量栈预算 | 同包runtime的 `RawDevice::AllocStackPhyBaseDavid` 按芯片数×(AIC数+AIV数)×32KiB分配；`UpdateKernelsMinStackSizeInfo` 使用kernel元数据检查需求 | 原host无需显示分配栈；先按下一段读原kernel需求。这里的32MiB仅为整个栈区的隔离预算，不是单kernel允许用32MiB |

据此，例中queue保留区为 `[0x9000000000,0x9000040000)`：swap从`0x9000000040`保留`0x200`；SQ为`[0x9000001000,0x9000021000)`；CQ为`[0x9000030000,0x9000040000)`。stack从`0x9020000000`保留`0x2000000`字节；code/参数/数据起点是操作者选择的其它不重叠地址。**这个参考布局只用于当前单die、单block、普通非SIMT AIV、独占该case地址空间的路径**。它不是通用分配器；不同输入大小可移动数据地址或扩大已映射区，但须保持指针、初始化、回读及CLI边界一致。

### 无启动读取kernel栈需求

当前 CCE 的 `.ascend.meta.<入口>` 是little-endian TLV：uint16 type、uint16 payload长度、payload；**tag 8、长度4是uint32的minStackSize（字节）**。依据为runtime `GetKernelTlvInfo → ElfParseTlvInfo → ElfKernelMinStackSizeInfo → UpdateKernelsMinStackSizeInfo`。先把 `A6_SKILL_DIR` 设为仓库根，`LINKED_ELF`、`ENTRY` 设为 §1 的链接产物和原入口。下面用现有helper先验证ELF，再只读元数据；不用额外Python包、不执行kernel、不猜shape：

<!-- stack-check -->
```bash
python -B - "$A6_SKILL_DIR" "$LINKED_ELF" "$ENTRY" <<'PY'
import struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / 'scripts'))
from prepare_camodel_case import extract_elf
blob = Path(sys.argv[2]).read_bytes()
extract_elf(blob, sys.argv[3])
shoff = struct.unpack_from('<Q', blob, 40)[0]
stride, count, names_index = struct.unpack_from('<HHH', blob, 58)
sections = [struct.unpack_from('<IIQQQQIIQQ', blob, shoff + i * stride) for i in range(count)]
def contents(section):
    return blob[section[4]:section[4] + section[5]]
names = contents(sections[names_index])
matched = [s for s in sections if names[s[0]:].split(b'\0', 1)[0].decode() == '.ascend.meta.' + sys.argv[3]]
assert len(matched) == 1, '无唯一kernel元数据；需原编译资源报告，不能将缺失当作零栈'
meta, offset, stack = contents(matched[0]), 0, []
while offset < len(meta):
    assert offset + 4 <= len(meta), 'truncated TLV'
    tag, size = struct.unpack_from('<HH', meta, offset)
    offset += 4
    assert offset + size <= len(meta), 'truncated TLV payload'
    if tag == 8:
        assert size == 4, 'unknown minStackSize encoding'
        stack.append(struct.unpack_from('<I', meta, offset)[0])
    offset += size
assert len(stack) == 1, '缺少或重复minStackSize；需原编译资源报告'
print('min_stack_bytes=', stack[0], 'ordinary_scalar_slot_bytes=', 0x8000)
assert stack[0] <= 0x8000, '超出普通标量栈槽；不能只扩大--stack-bytes冒充配置成功'
PY
```

原编译目标/host为普通非SIMT AIV、上述需求在默认32KiB槽内且未改变模型栈模式时，可以采用本参考栈预算，不要求原host提供固定栈指针。元数据缺失并不等于kernel不能用：可取原编译器资源报告说明需求；无法取得则明确记录“kernel栈需求未证”，不要签字代替数据。自定义大栈、SIMT/动态栈、不同拓扑的各核栈偏移及多任务并发**未由本参考布局覆盖**；不能把一个kernel的通过或32MiB预留量推广为这些情况的容量上界。

helper 的 `--gm-region BASE:BYTES`、`--queue-region BASE:BYTES`、`--stack-bytes BYTES` 是显式校验边界，不是第二份任务JSON或自动分配器。它检查区间正数、uint64解析及原生SQE低48位地址边界、保留区/代码/参数/每份输入互不重叠且都在GM区内；在本单die/SQ id0协议内，helper固化swap512字节、SQ `0x20000`字节、CQ `0x10000`字节，检查三者完整区间都在queue-region内、互不重叠及基址64字节对齐；代码/参数/栈基址仍须64字节对齐。无需再手算同一队列区间；失败返回2且不创建case。**helper仍不检查栈元数据或陌生模型版本支持关系**，栈需求继续按上节取原元数据/资源报告，未知不得冒充已证。此容量限制只属于adapter，不上移到原生cases公共validator。回读只允许在已初始化输入、代码或参数区内，不允许跨区或读取未声明内存。

## 4. 离线适配命令

设置 `A6_SKILL_DIR` 为仓库根；`CASE_INPUT` 指向上述JSON和原文件所在目录；`LINKED_ELF`、`ENTRY` 来自原链接产物/host；`A6_RUN` 为已创建的独立运行目录；`LAYOUT_SOURCE` 记录 §3 核对的配置文件/字段和所选区间，不要求原 host 有固定地址。`--output-dir` 的末级目录必须字面命名为 **case** 且尚不存在；已有完整case走原流程，不在其上重做适配。JSON内输入name相对 **task.json所在目录**，不是当前cwd；仅接受安全相对路径，不接受 `..`、绝对路径或符号链接。输出名称限定为互不重名的 `readback/<filename>`（大小写也不能碰撞）。

下面完整命令只准备文件；若更换示意布局，同步修改task/queue和对应CLI边界。仅在已核原ABI与可搬移代码合同后传确认参数。

<!-- prepare-command -->
```bash
python -B "$A6_SKILL_DIR/scripts/prepare_camodel_case.py" \
    --elf "$LINKED_ELF" --entry "$ENTRY" \
    --task "$CASE_INPUT/task.json" --queue "$CASE_INPUT/queue.json" \
    --output-dir "$A6_RUN/case" --abi ptr64 --code-position-independent \
    --gm-region 0x9000000000:0x100000000 \
    --queue-region 0x9000000000:0x40000 --stack-bytes 0x2000000 \
    --layout-source "$LAYOUT_SOURCE"
```

检查返回码为0，并用 `read_file` 查看 `case/preparation.json` 与生成JSON：

- `case/top.json`、`payload/op_top.json`、`payload/<name>_sq.json`、`payload/<name>_task.json` 是模型原生文件。
- `payload/kernel.bin` 是完整负载；`payload/inputs/<slot>.bin` 是输入逐字节副本。除BIN文件/入口偏移及输入副本文件名外，不改task语义；queue内容保留。
- `preparation.json` 记源路径/SHA、helper SHA、生成文件SHA、ELF身份/镜像大小、参数字节串、显式布局来源/各区间，以及共享校验的 `case_validation` 和 `model_started:false`。它不是启动成功或数值通过收据。
- 新case目录已存在、路径含链接、格式/布局/ABI不支持时返回2；输入格式/布局拒绝发生在建目录前；写盘后由共享 `validate_case` 校验生成的原生图，成功才写 preparation 收据。写盘或生成后校验故障可能留部分新目录，缺最终收据不能使用；保留失败证据，换新目录，不覆写续跑。运行目录须由操作者独占，不能与其它进程并发改名/替换文件。

## 5. 接回唯一运行流程与原校验

适配成功后回到 [sim 文件加载路径第2步](../execution/sim/SKILL.md#2-在全新目录准备副本)：先显式执行同一 `validate_sim_case.py --case-dir "$A6_RUN/case"`，失败停止；通过后准备同包 `sim`/库/必要配置副本；照原 [配置确认](../configuration/SKILL.md) → [即时资源门](../resources/SKILL.md) → 现有sim命令运行。helper 不创建模型库、不设置线程、不查资源、不生成runner；它不能旁路任何启动门。

### 无启动核对JSON与CFG的优先级

在当前包中，`libcommon.so` 的 `camodel_file_config::get_config_by_filename` 取内置CFG文本，再经 `CamodelJsonConfig::patch_cfg` 覆写白名单字段，之后 `SoC_MP::read_configure_file/getThreadCnt` 才消费线程数。`sysconf` 是 `soc_mp.cfg` 的配置别名；`esl_top_thread_cnt` 是可覆写字段。JSON路径由 `CamodelJsonConfig::discover_config_path` 优先取非空 `CAMODEL_CONFIG_PATH`，否则寻找库目录的 `camodel_v121.json`。因此不能把磁盘 `soc_mp.cfg` 中的4和所选JSON中的32当作两个尚待试跑的线程值：**该路径预计取JSON的32**，也不要靠修改SDK的CFG抢优先级。

先执行既有配置skill的 `prepare_model_config.py`，按原default/explicit规则生成运行专用JSON，并显式导出其绝对路径为 `CAMODEL_CONFIG_PATH`。下面只检查文件并报告预计值；不要为查配置执行 `sim --help`、加载 `.so` 或启动ACL host。`MODEL_DIR` 为已选同包模型目录：

<!-- config-check -->
```bash
python -B - "$MODEL_DIR" "$CAMODEL_CONFIG_PATH" <<'PY'
import hashlib, json, re, sys
from pathlib import Path
model, selected = Path(sys.argv[1]), Path(sys.argv[2])
assert selected.is_absolute() and selected.is_file(), '需要已导出的可读绝对JSON路径'
raw = selected.read_bytes()
config = json.loads(raw)
assert not ('sysconf' in config and 'soc_mp.cfg' in config), '不要同时设置别名和原节名'
section = config.get('sysconf', config.get('soc_mp.cfg', {}))
threads = section['esl_top_thread_cnt']
assert type(threads) is int and threads > 0
cfg = (model / 'soc_mp.cfg').read_text()
base = re.search(r'^\s*esl_top_thread_cnt\s+(\d+)', cfg, re.M)
assert base, '所选包不匹配本文CFG格式'
print(json.dumps(dict(selected_json=str(selected), sha256=hashlib.sha256(raw).hexdigest(),
    cfg_text_threads=int(base[1]), expected_threads=threads, runtime_consumed=False)))
PY
```

这是已核消费链上的**启动前预计值**，不是当前进程的实际线程数；最终JSON不得另行覆写本文未覆盖的地址映射/栈模式后仍套用参考布局。保留配置helper收据及上述输出，后续仍按原配置skill核真实消费日志、按资源skill重新取即时样本。存在其它模型进程时仍不准并发，不停它、不降线程绕门；资源阻塞与case是否已准备好分别记录。

模型自然结束后，按原用例/host oracle读取 `case/payload/readback/`，检查文件存在和精确长度，保留原输出比较、保护区和源不可变检查；不能只检查有效元素而漏掉原边界校验。缺oracle时标记数值未验证，不用重复哈希或零退出冒充数值通过。另核原模型退出和任务完成，再执行原 [日志结果判读](log-reading.md) 与 [共同性能汇总](cycle-performance.md)。不为补回读或性能报告自动重跑，不改原比较规则。
