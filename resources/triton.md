# Triton 分支资源检查

仅用于选定环境后的 npusim 或直接 CAModel（含默认回退）的 `A6_INPUT_KIND=triton`。不是第四执行器。普通 Python/pytest、native 和 sim/cases 跳过本页，仍走各自的配置和通用资源门。

## 导入前必查：上下文复用与反向计算

在任何用例导入、pytest collection、设备初始化或模型启动前执行。示例、纯前向、已修复环境也必须查；只读源码、清单和顶层 spec，不导入后端。修复步骤只用[环境文档的源码修复与反向规避](../references/environment.md#triton-native-context)。

1. **每轮检查上下文复用实现。** 以最终解释器、原调用的 cwd 和搜索顺序定位实际 Triton、Ascend `driver.py`、`_build_npu_ext`、`npu_utils.cpp`、编译分支和缓存键。沿 kernel 加载路径核 `cann_set_device`：已有有效同设备 context 时是否跳过重复设置，其他情况是否保留原设置路径。已有等价实现不重修；确认走有缺陷的 ACL 路径才按环境文档修复并核 diff。其他实现须证明等效或明确不适用并记依据，不能盲套；来源、分支或语义不明即停止询问，不能凭版本或崩溃猜测。
2. **逐入口判断反向计算。** 按实际选择范围追踪包装器、训练循环、`backward`、`torch.autograd.grad`、自定义反向及间接调用，不能只搜字面量。范围不明先澄清。无反向记不适用；涉及反向必须判断 autograd 规避方案是否适用。仅已确认相同用例、PyTorch、torch_npu、Triton loader、模型组合，或有源码/机制证据确认该实现反向工作线程重复设置设备时，才按环境文档局部规避。已有等价处理不叠加；判据未确认则记录原因并保留原调用，不因有反向就修改，也不要求重新复现故障。
3. 修改仅在授权的 Triton 安装和用例**隔离副本**中进行，不改共享环境、SDK 或原输入。核实实际消费者指向副本，保留原命令语义、参数、数据和 oracle；新进程、独立空 `TRITON_CACHE_DIR`、原生构建，不注入库。确认需要处理但不能安全完成则停止。

### 隔离副本的工具权限

Agent 从可信原安装复制时保留 mode（如 `cp -a`）。按后端源码列出相关包内工具的相对路径，在原件和副本分别用 `readlink -f`、`stat -Lc '%a'`、`sha256sum` 对照链接目标（按包根换算）、权限和摘要，核清单是否一致。复制丢件、变权或意外指回原安装即停，从可信原件重新制备；不能借外部替代掩盖复制损坏，不批量加执行位、不改共享安装。原本不可执行且未选中的占位文件不构成复制损坏。

按实际后端查找顺序，在最终解释器、用户、cwd 和环境中核包内路径、环境覆盖、build 和 PATH，不能只看 `command -v`。对每个实际选中的工具独立确认来源可信、真实路径及 `os.access(path, os.X_OK)`，再由 Agent 对该可信绝对路径执行 `--version`，留存解析依据、别名与真实路径、mode、摘要、命令、退出码和输出。无法核实或执行失败即停。不得从收据直接执行程序。

新流程只要选用工具，就必须在 `source.files` 按下述文件记录格式同时提供：

- 每个选中工具一个 `tool:<名称>`，名称非空且唯一，可用别名，路径填解析后的绝对真实路径，不要求文件同名。例如 `tool:FileCheck` 可指向包根 `FileCheck`，`tool:triton-opt` 可指向合法外部替代。不同版本不要求三件齐备。
- 单独一个 `tool_versions` 绑定汇总上述逐项取证的非空文件；它是数据，不是可执行工具。

`pre`、`check` 核两类键成对出现、文件非空、真实路径与摘要，只对 `tool:` 记录复核执行权限，不扫未选中的包内工具，不执行收据程序。两类键都没有时兼容旧收据或确实未用工具的分支，不能据此认定工具已验。Agent 须核实选中集合完整、版本内容与实际解析一致，无工具时在 `source.versions` 说明依据；新轮不得以旧格式省略已选工具。

## 启动前收据

先落实最终副本、命令、cwd 与依赖解析，再做上述检查和必要修改。Agent 在配置确认前用 `write_file` 新建 `$A6_RUN/triton-compat.json`。以下字段必填；所有文件记录统一为 `{"path":"绝对真实路径","sha256":"小写十六进制 SHA-256"}`，用 `sha256sum` 对实际文件取值。仅 `source.files` 五个必需键之外的辅助源码（如 `pkg/__init__.py`）允许零字节，仍须核验真实路径与 SHA-256；必需源文件、修复原件、diff 和运行证据均须非空。不得用原件摘要冒充副本。

- `source`：`run`、`cwd`、`cache` 为本轮目录、实际工作目录、轮内独立缓存的绝对真实路径；`execution` 为 `npusim` 或 `CAModel`；`command` 为字符串数组（前者只放完整 `A6_USER_COMMAND` 一个元素，后者逐项对应 `A6_APP_CMD`）；`versions` 为解释器、框架、后端、模型组合身份说明。`files` 对象按 `python`、`case`、`driver`、`builder`、`utils` 分别列解释器、实际用例、driver、构建实现、工具源码的文件记录；其他参与文件按唯一键补全。
- `context`、`autograd`：各写非空 `criteria`（判据和证据位置）、`reason`、`applicability`（`适用`、`不适用`；仅涉及反向的 autograd 可写 `未确认`）、布尔 `needed`、`applied`。仅适用且本轮确需修改时两者同为 true，并提供 `before`（留存原件）、`diff` 文件记录；修改后分别绑定 `files.utils`、`files.case`（反向修改在依赖时以该调用文件为 case，另列入口）。已有等效实现、不适用或未确认均为双 false。`autograd` 另写布尔 `backward` 和调用点字符串数组 `calls`；无反向必须为 false、空数组、不适用。
- `capture`：`method` 说明如何在加载后、退出前采集应用及相关子进程映射；`maps` 为轮内预定证据绝对路径。

两入口均按本页合同调用 [校验器](../scripts/check_triton_compat.py)：`pre RUN MODE CACHE -- COMMAND...` 从实际 cwd 核对并独占创建 `triton-compat.sha256`，签收后禁止覆盖副本或改动命令、环境和收据。仅首个独立的 `--` 是协议分隔符，其后逐项保留原始参数，包括 CAModel 参数中的独立 `--`；npusim 原命令仍为单个字符串。`check` 同参，在每次即时门前重新核签和重算文件摘要。缺项、漂移或非零退出均停止；变更另开新轮。脚本不启动用例、不自动修补；源码语义、实际命令解析、组合身份和适用性由 Agent 判定。签收不能替代通用资源门。

## 运行后逐项验收

运行中留取实际用户进程（不是外层包装器）的 `/proc/<pid>/maps` 或等价证据。退出后另存 `triton-compat-result.json`，关联启动前收据 SHA-256，即使失败也逐项记录：

1. 核映射中 `npu_utils.so` 与模型库的真实路径、SHA-256，对照本轮构建日志、缓存、源身份和所选包。对实际映射的扩展执行 `readelf -Ws "$mapped_so"` 核符号；上述 ACL 复用路径预期有 `aclrtGetCurrentContext`、`aclrtGetDevice` 和回退 `aclrtSetDevice`。其他实现按事先确认的等价路径核对应符号和调用证据。符号存在本身不证明分支正确，缓存中另一个库也不能替代。
2. 核完整原用例的比较项、结果与误差，独立核原应用自然退出码为 0 和执行器状态；数值成功但异常退出仍失败。保留失败日志和栈，不强退掩盖。映射、符号、结果或退出证据缺失记未验证，不得判通过。

Agent 写结果收据后必须执行入口的 `post RUN MODE`（独立验收，不覆盖原退出码）。字段：`pre_sha256` 为签收时前收据摘要；`status` 为 `passed`、`failed` 或 `unverified`；`natural_exit` 为布尔值，`app_exit`、`executor_exit` 为实际退出码（直接 CAModel 两者均取应用码）。`evidence` 中 `maps`、`symbols`、`result`、`build` 分别绑定轮内映射、符号输出、原比较结果与构建证据，`extension`、`model` 绑定实际映射的扩展及模型库，均用上述文件记录。失败或缺证也要写收据，未知值写 null 并说明原因，禁止补造。仅全部语义核验通过才填 passed；脚本重核前收据和文件、映射采集路径、退出码文件、双零和自然退出，非零一律不通过。返回 0 只表示记录一致，不证明证据内容或进程归属。
