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
| `A6_MODEL_THREADS` | 留空表示未指定，先取模型默认再自动适配；非空为有来源的正整数期望值，不是AI core数或grid。加载器不改模型配置，最终值与实际生效按配置子skill及日志确认 |
| `A6_MODEL_ENV_SCRIPT` | 可选，CANN 未自动加载模型环境时额外 source 的脚本 |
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

模型线程可能由CFG、JSON或其他配置读取。即使出现`Alias: sysconf -> soc_mp.cfg`，也要核对实际加载文件和优先级，不能凭别名认定读取了CFG。两入口共用[配置确认](../configuration/SKILL.md)的输入归一与环境适配流程，使用独立副本，不修改SDK/用户原文件/共享配置；启动前再做[资源检查](../resources/SKILL.md)。生效值以消费者证据为准，未知时明确报告。`A6_MODEL_CONFIG`仍是可选诊断输入，不冒充本轮最终`MODEL_CONFIG`。

<a id="triton-native-context"></a>
## Triton 上下文复用：源码修复与原生编译

部分组合在 kernel 加载时重复调用 `aclrtSetDevice`，需要在已有同设备 ACL context 时复用它。先确认调用路径和当前实现，不只凭 SIGSEGV 决定修复。直接修改所用 Triton 的 `npu_utils.cpp`，让其原生构建路径生成扩展库；不注入预编译 `.so`，不 monkeypatch driver。旧配置中的 `A6_NPU_UTILS_SO` 与 `PROBE_NPU_UTILS` 已不再消费，可删除，无需替代配置项。

1. 激活选定环境后，用同一解释器定位实际模块候选。以下只查顶层 spec，不导入 Ascend 后端或探测设备；不要为找路径导入 `triton.backends.ascend.driver`：

   ```bash
   python - <<'PY'
   import importlib.util
   import sys
   from pathlib import Path
   spec = importlib.util.find_spec('triton')
   if spec is None:
       raise SystemExit('当前解释器找不到 Triton')
   print('python:', sys.executable, 'triton:', spec.origin)
   for root in spec.submodule_search_locations or []:
       backend = Path(root) / 'backends/ascend'
       for name in ('npu_utils.cpp', 'driver.py', 'utils.py'):
           path = backend / name
           print(path, '存在' if path.is_file() else '不存在')
   PY
   ```

2. 用 `read_file` 读取定位到的 `npu_utils.cpp`、`driver.py` 及 `_build_npu_ext` 实现，核实选中源码、构建命令和缓存逻辑；有路径覆盖、多份安装或自定义后端时先确认实际消费者。目标 Python 的开发头文件、C++ 编译器及所选 CANN 的头文件/链接库必须满足既有 `_build_npu_ext` 要求；缺依赖先报告，不擅自安装，也不要求重编整个 Triton。
3. 仅在用户授权的目标或独立安装副本操作，先备份源码并记录路径、版本和 SHA-256。用 `patch` **只替换 ACL 分支的 `cann_set_device` 函数**为下文；已有同等修复则不重复修改。若当前实现不同，先核对条件编译和 API，不能盲套；旧 `rtSetDevice` 分支保持原样。不改 SDK/torch_npu 的其他代码，激活脚本也不会自动修改安装。

   ```cpp
   static inline cann_error cann_set_device(int32_t device) {
     aclrtContext current = nullptr;
     int32_t current_device = -1;
     if (aclrtGetCurrentContext(&current) == ACL_SUCCESS && current != nullptr &&
         aclrtGetDevice(&current_device) == ACL_SUCCESS && current_device == device) {
       return ACL_SUCCESS;
     }
     return aclrtSetDevice(device);
   }
   ```

4. 核对 diff 仅包含该函数，记录修改后哈希。按 [Triton 入口](../triton/SKILL.md) 新建独立 `TRITON_CACHE_DIR`，用**新 Python 进程**验证；源码修复须在导入算子前完成，FA 导入阶段可能查询设备属性。在含上述构建路径的版本中，首次需要 NPUUtils 且缓存未命中时由 Triton 自动编译、缓存并加载 `npu_utils.so`，无需外置库复制或手工注入。核对实际 driver 是否以源码参与缓存键；有的版本将 CANN 版本、torch_npu 版本和源码组成 MD5 键，命中直接加载，未命中调用 `_build_npu_ext`。不能将这套键推广到所有版本；进程内已加载模块还可能复用，故改 `.cpp` 后不能沿用旧进程。保留源文件哈希、构建日志、该独立缓存中的产物及实际加载路径，确认不是旧库；编译成功不代替数值与退出验收。

### `TRITON_ALWAYS_COMPILE` 的作用

准确名称是大写 `TRITON_ALWAYS_COMPILE`，不是 `triton_always_compile`。需要强制 kernel 编译的独立诊断轮可在启动新进程前设置：

```bash
export TRITON_ALWAYS_COMPILE=1
```

核对所用版本的 `knobs.py` 和 `compiler/compiler.py`：该开关在 kernel 编译路径绕过 metadata cache 命中返回，不是 `npu_utils.so` 的强制重建开关，也不保证绕过进程内所有缓存。扩展库是否重建仍由实际 driver 的源码/缓存逻辑决定；上面的新进程、新独立缓存用于验证源码修复。不要将它设为所有运行的长期默认，诊断结束后恢复原设置。

仅注释 `torch.npu.set_device(0)` 不能阻止 loader 内部调用；不要用 `os._exit()` 隐藏收尾错误。

### 用例中调用反向计算时的临时规避

在 A6 模拟器运行前，检查算子的 Python 用例入口是否调用 `.backward(...)`。有这种写法，就在独立运行副本中按下面的例子包住原调用；没有就跳过。不需要先做引用计数或退出栈诊断。

例如，附带 FA 用例原来写的是：

```python
result.backward(load('do').npu())
```

运行副本中改为：

```python
with torch.autograd.set_multithreading_enabled(False):
    result.backward(load('do').npu())
```

保留原调用的对象和全部参数，只增加外层 `with`；不改 kernel、输入、容差或比较标准，也不全局禁用线程。这是临时规避 PyTorch 反向计算线程重复设置设备、导致模拟器收尾异常的办法，与上面的 Triton loader 源码修复配合使用，不是 SDK 根治。

附带 FA 已用这个写法与 Triton 源码修复组合验证过：四项数值检查通过且自然退出 0。仓库中的用例入口仍保留原写法，运行前按上述步骤修改副本。应用后仍须跑完整原用例，同时检查数值和自然退出，不能只看数值 PASS；未成功则保留失败日志再诊断，不用 `os._exit()` 或额外 reset 掩盖退出错误。

## 故障定位

1. 未出现编译：检查模块、输入合法性及导入依赖。
2. Cannot select：核对实际前后端、A6 BC 与目标，保留失败 IR。
3. 初始化后无输出：核对运行配置，不以 cannsim 返回0为数值通过依据。
4. 浮点异常中止：按 [异常策略诊断](floating-point-exceptions.md) 核对配置、临时对照并恢复。
5. 结果正确但退出异常：保留退出栈、上下文复用情况和实际模型库映射。常规流程关闭 core dump 以免产生大文件；若要定位 SIGSEGV，可另建独立诊断轮，在确认磁盘容量及系统 core_pattern 后启用 core dump，或用调试器捕获栈。不要因数值通过而跳过收尾，也不要将崩溃一律归因于重复 set_device。

`CANNSIM_NO_DELAY=1` 关闭工具人为等待，不是硬件加速开关。OMP/MKL 线程和模型主机线程也不等于 AI core 数。环境串用时从新 shell 激活指定配置，先查明来源，不把长串 unset 当作通用前置步骤。
