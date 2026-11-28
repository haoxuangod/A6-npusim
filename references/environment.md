# 环境配置与诊断

## 首次配置

将 `config/environment.example.sh` 复制到自己机器的配置文件（例如 skill 内的 `config/environment.local.sh`），填写绝对路径。`*.local.sh` 不纳入 Git；把 skill 交给其他 agent 或机器时，传模板和变量说明，不传本机路径配置。不要把模板中的 `/path/to/` 原样用于运行。

在独立 bash 中加载：

```bash
source /path/to/A6-npusim/scripts/activate.sh /path/to/environment.local.sh || exit 1
```

配置是 shell 文件，只加载可信内容。不要在 source CANN 之前额外启用 `set -u`，部分安装包的环境脚本会读取未定义变量。加载器只验证路径、激活环境及设置变量，不初始化 NPU、不创建运行目录、不修改模型配置。

| 变量 | 含义 |
| --- | --- |
| `A6_PYTHON_ENV` | 含 `bin/activate` 和 `bin/python` 的虚拟环境，安装匹配的 torch、torch_npu 和 Triton Ascend |
| `A6_CANN_ENV_SCRIPT` | CANN 的 `set_env.sh`；须核实它提供 `npusim` 还是 `cannsim`，不能仅凭包名推断 |
| `A6_TOOLCHAIN` | 配套的 `bin/bishengir-compile` 与 `lib/meta_op.*.bc` 所在安装目录 |
| `A6_HIVMC_BIN` | 含 hivmc-a5 的目录；也可选用记录实际调用路径的 wrapper 目录 |
| `A6_BISHENG_BIN` | 含 bisheng 的目录，映射到 `BISHENG_INSTALL_PATH` |
| `A6_RUN_ROOT` | 新运行目录的父目录，不是模型安装目录 |
| `A6_SIM_SOC` | 当前 npusim/cannsim 支持的型号，例如 Ascend960；须核对本包 CLI |
| `A6_MODEL_THREADS` | 期望的主机模型线程数（正整数），不是 AI core 数或 grid；加载器只导出变量，不改模型配置。生效值按当前消费者及其日志确认 |
| `A6_MODEL_ENV_SCRIPT` | 可选，CANN 未自动加载模型环境时额外 source 的脚本 |
| `A6_NPU_UTILS_SO` | 可选，当前 ABI 已验证的上下文复用库；留空使用原生实现，映射到 `PROBE_NPU_UTILS` |
| `A6_BUILD_MANIFEST` | 可选，工具链构建来源及产物哈希记录 |
| `A6_MODEL_CONFIG` | 可选，从模型失败日志确认的 TOML 路径，仅供显式诊断流程使用 |
| `A6_SKILL_DIR` | 加载器自动确定的 skill 目录，无需填写，供复制测试资产使用 |

配置路径存在不等于环境兼容。换编译器后使用新缓存；选择用户指定的基线或修复版，不因目录名含“最新”就替换。构建记录若含工作区补丁，同时核对提交、补丁及产物哈希，不能只看 source_commit。

## 环境检查

以下示例只查询 distribution 元数据和顶层模块 spec，不导入 torch/Triton 后端或初始化设备；它不是运行兼容性验证：

```bash
command -v python bishengir-compile hivmc-a5
python - <<'PY'
import importlib.metadata as m
import importlib.util as u
for name in ('torch', 'torch-npu', 'triton', 'triton-ascend'):
    try:
        print(name, m.version(name))
    except m.PackageNotFoundError:
        print(name, '无此 distribution 元数据')
for name in ('npusim', 'cannsim', 'triton', 'torch', 'torch_npu'):
    spec = u.find_spec(name)
    print(name, '未找到' if spec is None else
          {'origin': spec.origin,
           'search_locations': list(spec.submodule_search_locations or [])})
PY
```

不要只凭 wheel 名称判断是否包含 Ascend 后端。CANN、hivmc、bisheng、模板 BC 和模型必须兼容；配置文件不负责安装或修复版本组合。

入口模块按包而异，`npusim`、`cannsim` 也可能同时存在于同一环境。以上检查给出加载候选位置；继续核对当前包的 `record --help`、安装源码和实际运行收据。不要查询 `triton.backends.ascend` 的 spec 来替代顶层检查：子模块查找可能导入父包并触发设备探测。元数据存在或 spec 可发现不证明后端可运行。

CANN 的 `set_env.sh` 如何设置 Python 路径、是否额外 source 模型环境，取决于安装内容。需要额外模型脚本时在 `A6_MODEL_ENV_SCRIPT` 中指定，不依赖父 shell 遗留变量，也不把本地补丁当作原厂功能。

模型接入方式因包而异。检查实际入口的模型路径解析、环境变量消费者和启动日志；某些包通过 `ASCEND_TOOLKIT_HOME` 与 SoC 映射选择目录，另一些接入可能读取 `CA_MODEL_PATH`。不能将某一版 `npusim/core/record/paths.py` 的行为推广到全部安装，也不能一概忽略 cwd 配置。核查版本以实际用户进程 maps 和文件哈希为准，兼容上报的 SoC 字符串不代表实际模型版本。

模型线程可能由 CFG、JSON 或其他配置读取。即使出现 `Alias: sysconf -> soc_mp.cfg`，也要核对实际加载文件和优先级，不能凭别名认定读取了 CFG。配置变更应在支持的独立配置或安装副本中进行；共享配置必须先取得授权、等待使用者结束并备份恢复，不得影响在用安装。生效值以消费者证据为准，未知时明确报告。

## 可选的上下文复用适配

部分组合在 kernel 加载时重复调用 `aclrtSetDevice`，需要在已有同设备 ACL context 时复用它。只有已确认需要且库与当前 Python/Triton/CANN ABI 匹配时才填写 `A6_NPU_UTILS_SO`。不要只因出现 SIGSEGV 就默认使用别处的二进制。将已验证的适配库保存在稳定的环境目录后再配置，避免依赖会被清理的临时诊断目录；同时保留其来源、版本和哈希。

附带测试读取 `PROBE_NPU_UTILS`，非空时将库复制到本轮 `TRITON_CACHE_DIR/fixed-utils/npu_utils.so`，在首次 Triton launch 前替换 `NPUUtils._build_or_get_cached_so`。launcher 可能依赖库路径末两级定位文件，不能直接返回外部目录的路径。FA 导入阶段可能查询设备属性，适配必须在导入算子之前完成。该私有方法随版本可能变化，换包后重新核对。

`PROBE_NPU_UTILS` 是这些测试入口约定的变量，不是 cannsim 标准开关。用户自己的入口若不读取它，配置不会自动生效；仅注释 `torch.npu.set_device(0)` 也不能阻止 loader 内部的调用。不要用 `os._exit()` 隐藏收尾错误。

## 故障定位

1. 未出现编译：检查模块、输入合法性及导入依赖。
2. Cannot select：核对实际前后端、A6 BC 与目标，保留失败 IR。
3. 初始化后无输出：核对运行配置，不以 cannsim 返回0为数值通过依据。
4. 浮点异常中止：按 [异常策略诊断](floating-point-exceptions.md) 核对配置、临时对照并恢复。
5. 结果正确但退出异常：保留退出栈、上下文复用情况和实际模型库映射。常规流程关闭 core dump 以免产生大文件；若要定位 SIGSEGV，可另建独立诊断轮，在确认磁盘容量及系统 core_pattern 后启用 core dump，或用调试器捕获栈。不要因数值通过而跳过收尾，也不要将崩溃一律归因于重复 set_device。

`CANNSIM_NO_DELAY=1` 关闭工具人为等待，不是硬件加速开关。OMP/MKL 线程和模型主机线程也不等于 AI core 数。环境串用时从新 shell 激活指定配置，先查明来源，不把长串 unset 当作通用前置步骤。
