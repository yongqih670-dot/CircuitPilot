# Task 9.9 独立设备部署检查

日期：2026-10-28（Asia/Shanghai）。本机恢复和文件复验已通过；独立设备尚未验证。
当前步骤只准备设备并检查文件身份，不生成 calibration/holdout，不初始化账本，不启动 ngspice。

## 尚不清楚设备环境时先做初查

用户已确认有独立设备，但尚不清楚环境配置。先不安装软件、不复制私钥，在**独立设备**的
PowerShell 粘贴以下命令并回传 JSON 输出。此命令只读取系统信息、命令位置和路径是否存在，
不会执行 Python、ngspice 或安装程序，也不读取密钥和样本。路径中的用户名可以脱敏。

```powershell
[pscustomobject]@{
    CheckScope = 'preliminary_only_not_frozen_environment_validation'
    WindowsVersion = [Environment]::OSVersion.Version.ToString()
    Is64BitOS = [Environment]::Is64BitOperatingSystem
    Is64BitPowerShell = [Environment]::Is64BitProcess
    PythonCommands = @(Get-Command python,python3,py -ErrorAction SilentlyContinue | Select-Object Name,Source)
    AnacondaPythonExists = (Test-Path -LiteralPath 'C:\Anaconda\python.exe')
    DriveFExists = (Test-Path -LiteralPath 'F:\')
    ProjectDirectoryExists = (Test-Path -LiteralPath 'F:\芯片设计\CircuitPilot：Agentic Circuit Simulation and Optimization Platform')
    ProjectPythonExists = (Test-Path -LiteralPath 'F:\芯片设计\CircuitPilot：Agentic Circuit Simulation and Optimization Platform\.venv\Scripts\python.exe')
} | ConvertTo-Json -Depth 4
```

PythonCommands 为空或路径不存在不是操作失败，而是待配置项；WindowsApps 下的 Python
命令别名不能证明解释器已经安装。初查不核验 Python/依赖版本，也不确认独立性、密钥保管或冻结身份。
本轮只在原执行设备试运行了这段只读命令；没有将原设备结果冒充独立设备结果。
拿到独立设备输出后，再决定需要安装哪些组件或是否需要审批路径迁移。

## 冻结环境要求

[deployment_inventory.json](deployment_inventory.json) 汇总实际冻结清单，完整路径和字节哈希在
`../freeze_candidate_successor/environment_identity.json`。

| 项目 | 冻结要求 |
| --- | --- |
| Python | 3.12.7，Anaconda 原构建，完整 sys.version 字符串必须匹配 |
| 数值依赖 | NumPy 2.5.1、SciPy 1.18.0、PyYAML 6.0.3；版本与清单内包文件字节均核对 |
| OS 与架构 | Windows，AMD64，64 位；Windows version 元组 `[10,0,26100,2,""]` |
| 数值环境变量 | 清单中的 MKL_NUM_THREADS、OMP_NUM_THREADS、OPENBLAS_NUM_THREADS、PYTHONHASHSEED、TZ 均为 null |
| 字节清单 | 1,630 个文件条目，共 176,073,110 字节；这不是完整安装包体积 |
| 路径 | 原校验器直接读取清单中的 C:、F: 绝对路径 |
| 仿真器 | 只核对固定可执行文件的 SHA-256，不运行版本查询或 smoke |

`requirements-research.lock` 是版本锁，不足以单独满足完整 Python 构建、绝对路径、
模型、可执行文件和包字节身份要求。移植 `.venv` 或使用另一 Python 发行版也不能假定等价。
本轮没有更改冻结环境要求，也未建立可重定位的授权适配层。

## 用户准备步骤

1. 准备执行代理无法访问的独立 Windows 设备。不要把私有工作目录映射或共享回本仓库。
2. 交付非敏感代码、冻结记录、完整历史排除登记及所需模型/依赖；不交付聊天凭据、私钥或用户配置。
   代码目录和运行时文件应满足现有绝对路径检查。仅 `git clone` 不会取得被忽略的运行环境和工具。
3. 在该设备的项目目录执行唯一的只读候选检查：

   ```powershell
   .venv/Scripts/python.exe -B scripts/task9_9_calibration.py
   ```

   期望退出码 0，输出 `candidate_review_only`、冻结实现身份及 `ngspice_starts: 0`。
   此命令不要求也不应提供 `--execute`。失败时保留实际报错，不修改清单、环境哈希或采样种子。
4. 用户在私有目录准备 age 和私钥保管流程，确认可解密及有受控备份；不向代理发送密钥、口令或私有目录内容。
5. 仅回传非敏感 readiness：独立设备是否准备完成、上述检查的退出码与输出、age 工具身份、
   私钥仅由用户保管且执行代理无法访问的确认。若环境不符，仅报告差异，不生成样本。

如果不能满足冻结环境，先审议最小可迁移性方案及身份映射，另行批准后再实施。
不得通过伪造设备标记、禁用校验或改哈希让独立设备“通过”。

## 后续顺序保持不变

设备确认后按已有条件授权生成 8 个 calibration，再在隔离设备生成 4 个 holdout；
历史和分区近邻排除失败时整批停止，不补点、不重抽。封存必须早于任何 calibration 测量结果。
真实仿真和 holdout 开启继续分别审批。

公开固定种子使参数具有可重建性；加密封存提供流程隔离和承诺核验，不应描述为不可重建的盲法。
不在当前步骤改变该协议。原操作边界见
[CUSTODIAN_HANDOFF.md](../final_freeze_preparation/CUSTODIAN_HANDOFF.md)。
