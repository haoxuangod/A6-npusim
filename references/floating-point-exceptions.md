# 浮点异常与模型中止策略

## 何时使用

编译已完成，模型报告 `vec_err_div_by_zero_t0`（除零）或 `vec_err_idata_inf_nan_t0`（Inf/NaN 输入），随后断言中止时，检查异常来自有效数据还是被输出 mask 排除的通道。`tl.store(..., mask=...)` 不等于前面的算术也受到掩码保护。

不同模型可能对同样的异常采取不同策略。A5 能通过、A6 失败，本身不足以证明 A6 编译分支错误。先保留原始 kernel、合法输入、失败日志和二进制，再测试模型策略。

## 开关及真实配置路径

对支持以下 TOML 字段的 968B7 模型，可核对其异常策略；其他包装或版本先查实际消费者：

```toml
[ARCH]
exception_break_en = 1  # 0 just report 1 report and break
```

- `1`：报告异常并中止。
- `0`：报告异常后继续运行；不会修正数据或屏蔽异常指令。

该开关描述模型处理可触发中止的异常时的策略，不代表每条 `vec_err_*` 日志必然触发中止。是否中止须依据本轮实际日志和退出状态，不能仅凭诊断名称推断。

这是模型异常中止开关，不是仅针对除零的开关。不要顺便修改 `exception_as_error` 或日志开关。

**以已有失败运行的模型日志打印的路径为准。** 修改前先选择本轮实际归档的 `npusim.log` 或 `cannsim.log`，检查其中的 `Config file`、`config file=`；顶层 `run.log` 可能截断长行。将确认的路径写入环境配置的 `A6_MODEL_CONFIG`，不要根据型号猜路径。

没有失败日志时，先按普通流程获取基线和实际配置路径；复测后再次核对日志中的路径。加载配置不会自动修改模型开关。

若模型读取的是安装目录，修改 cwd 的 `etc/` 副本不会生效；反之也不能猜测安装配置一定优先。不能只看某个副本中的值就认定测试有效，换模型后重新核对日志路径与字段支持情况。

## 修改和复测

在已按 [Triton 子入口](../triton/SKILL.md) 准备环境、独立工作目录、本包所需配置、独立缓存及原始用例后操作。优先使用消费者支持的独立配置或隔离安装副本，并确认实际加载路径。以下示例会临时写入指定文件，只能用于已授权且独占的诊断配置；不得影响在用安装。若必须操作共享配置，应先取得授权、等待使用者结束并阻止诊断期间的新任务进入，具备备份和恢复条件后才继续。

本段替代 Triton 子入口中普通的 npusim/cannsim 启动及退出码记录部分，不是追加执行第二次。完成环境、用例与依赖准备后，在同一个 `$A6_RUN` 中执行；相对路径 `profile`、`run.log`、`exitcode` 均位于该目录。先将配置路径和运行命令换成本轮实际值，命令可以携带参数，例如 `python -u app.py 3`。它保留配置原件、修改副本、退出码及日志，正常结束或 Python 异常后恢复原件。强制杀死外层进程或主机中断可能阻止 finally 执行，此时从备份恢复后再运行其他任务。

```bash
cd "${A6_RUN:?请先准备独立运行目录}"
# 查看完整命令行，确认没有其他模型运行共享安装配置。
pgrep -af '[n]pusim|[c]annsim|[e]sl|[c]amodel' || true
# pgrep 仅提供线索，不能替代共享使用者及机器锁核对。
: "${A6_SIM_MODULE:?按实际安装选择 npusim.main 或 cannsim.main}"
export A6_SIM_MODULE
: "${A6_MODEL_CONFIG:?请先将失败日志确认的配置路径填入环境配置}"
export A6_APP_COMMAND='python -u user_app.py'
python - <<'PY'
import os, re, subprocess
from pathlib import Path

config = Path(os.environ['A6_MODEL_CONFIG']).resolve()
backup = Path('exception-config.original.toml')
if backup.exists():
    raise RuntimeError('请使用新的测试目录，避免覆盖已有备份')
original = config.read_bytes()
modified, count = re.subn(
    rb'(?m)^(\s*exception_break_en\s*=\s*)1\b',
    rb'\g<1>0', original)
if count != 1:
    raise RuntimeError('未找到唯一的值为 1 的异常开关，请核对配置')
backup.write_bytes(original)
Path('exception-config.test.toml').write_bytes(modified)
Path('exception-config.path.txt').write_text(str(config))
try:
    config.write_bytes(modified)
    with open('run.log', 'w') as log:
        result = subprocess.run(
            ['python', '-u', '-m', os.environ['A6_SIM_MODULE'], 'record',
             os.environ['A6_APP_COMMAND'], '-s', os.environ['A6_SIM_SOC'], '-o', 'profile'],
            stdout=log, stderr=subprocess.STDOUT)
    Path('exitcode').write_text(str(result.returncode) + '\n')
finally:
    config.write_bytes(original)
    assert config.read_bytes() == original
    Path('exception-config.restored.txt').write_text('restored byte-for-byte\n')
PY
```

原值已经是 0 时，记录现状，不伪造一次 1→0 的对照；保留真实基线，也不要在结束时擅自恢复为 1。

## 如何判断效果

1. 检查本轮完整日志读取了预期配置路径；确认模型仍报告原异常而程序继续推进。
2. 检查实际 Triton 加载来源，避免意外加载安全分母等编译器补丁；比较基线与本轮 `.npubin` SHA-256。哈希不同不能宣称仅改变了模型策略，应继续核对产物差异。
3. 对全部有效输出进行 CPU/GPU 参考比较，检查有限值和误差，同时核对应用进程与 cannsim 退出码。仅退出成功不算数值通过。
4. 报告区分“异常仍存在，但继续执行后有效输出正确”和“异常已消除”。无效通道异常且有效输出正确时，不应直接记录为 kernel 算法或编译器错误；若有效结果仍错误，继续定位数据及转换过程。
5. 核对恢复标记和实际安装文件内容。默认只做本次诊断，长期保持开关为 0 必须符合用户的明确要求。
