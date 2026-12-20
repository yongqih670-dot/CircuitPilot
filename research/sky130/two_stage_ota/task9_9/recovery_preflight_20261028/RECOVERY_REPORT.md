# Task 9.9 证据恢复报告

日期：2026-10-28（Asia/Shanghai）。范围：恢复本机可复验状态与整理执行前部署条件。
用户指令为“根据分析，先完成下一项工作内容”；不构成仿真、正式采样、解封或 GitHub 推送授权。

## 缓存恢复与复验

恢复前，未修改的 `task9_9_final_preparation.py verify` 在历史模型缓存路径报
`FileNotFoundError`。TT、FF 各 5 个模型文件全部缺失；对应归档的大小和 SHA-256 全部匹配
原 `phase_b/environment.json`。本轮仅将归档原字节写回这 10 个缺失路径，没有重新生成模型。

| 检查 | 真实输出 |
| --- | --- |
| 恢复前缓存检查 | [cache_before.json](cache_before.json)：MISSING_CACHE，10 个缺失 |
| 恢复前冻结复验 | [verification_before.json](verification_before.json)：FAIL，FileNotFoundError |
| 恢复操作 | [cache_restored.json](cache_restored.json)：PASS，恢复 10 个 |
| 重复恢复检查 | [cache_idempotence.json](cache_idempotence.json)：PASS，新增写入 0 个 |
| 最终冻结复验 | [verification_final.json](verification_final.json)：PASS |
| 回归后冻结复验 | [verification_post_regression.json](verification_post_regression.json)：PASS |
| 本机部署清单 | [deployment_inventory.json](deployment_inventory.json)：1,630 个文件字节校验通过，独立设备未验证 |

冻结复验重新核对了 1,536 个历史保护文件、10 个 B2 文件、50 个父归档文件、
原 424 项测试记录的身份，以及原始 B1 输出和只读账本。B1 账本 SHA-256 仍为
`283dd9aee8db9b92e5ae5d1b1f71351373cb052e99facc6ae4ed2a77c68f78c7`，未恢复执行、清除 halt 或重置余额。
新增检查还绑定实际批准的 final_freeze_record，确认未把旧 proposal 当成最终冻结记录。

本轮只核对已有受保护清单的相关范围，没有重新遍历原 326,614 文件大清单；
也没有重做全新环境安装或真实 ngspice 集成测试。

## 恢复工具安全边界

新增 `scripts/task9_9_recovery_preflight.py`，不修改冻结实现。

- `cache` 默认只检查；显式 `--restore` 才补回缺失缓存。
- 写入位置限于原记录的 TT/FF 十个路径，源清单自身 SHA-256 固定。
- 写入前核验全部源文件及已有目标；不覆盖不匹配文件，不删除或清理目录。
- 拒绝符号链接和 Windows reparse point；采用排他创建并再次核验写入后字节。
- 每次输出使用新 JSON 文件；拒绝覆盖旧报告。
- `verify` 调用原只读验证器，阻止子进程、正式采样和真实账本初始化，保留 Task 10 阻断。
- `deployment` 只核对本机文件并列出迁移要求，不自动安装、复制环境或认证独立设备。

运行时缓存仍可被系统清理。以后再次缺失，可以先检查，再从归档恢复同一字节；
此维护工具没有移除冻结历史审计对原路径的依赖。若要支持路径重定位，必须另行设计和审批，
不能直接改旧清单或放宽身份核对。

## 测试记录

新增测试仅使用文件字节夹具和守卫检查，不构造研究用物理指标。
首次运行 19 passed、4 failed：NumPy 导入时的 Windows 平台查询尝试被测试守卫阻止。
已把依赖导入初始化移到操作守卫之前，与既有测试的导入顺序一致；未启动 ngspice。
修正后 23 项通过，随后增加了实际 final_freeze_record 身份的两个回归用例。
最终相关无仿真回归为 **485 passed in 732.88s (0:12:12)**，0 failures、0 errors、0 skipped。
其中 460 项为既有相关回归，25 项为新增恢复测试。
首次失败和中间通过 XML 均保留，最终结果见 [file_only_regression.xml](file_only_regression.xml)。

回归选择是原 378 项、successor 46 项、准备阶段 36 项及新增恢复测试，
不是全仓库包含真实 ngspice 的完整测试。原有控制流测试使用明确标记的合成夹具；
这些测试不提供 calibration、holdout 或真实故障注入的物理证据。

## 复验方法

在项目根目录执行，报告文件名必须尚不存在：

```powershell
.venv/Scripts/python.exe -B scripts/task9_9_recovery_preflight.py cache --report research/sky130/two_stage_ota/task9_9/recovery_preflight_20261028/cache_NEW.json
.venv/Scripts/python.exe -B scripts/task9_9_recovery_preflight.py verify --report research/sky130/two_stage_ota/task9_9/recovery_preflight_20261028/verification_NEW.json
```

只有第一条确认缺失且归档完好时，才在新报告路径上显式使用 `cache --restore`。
使用 `REGRESSION_TESTS.txt` 重跑同一无仿真测试选择：

```powershell
$recoveryTests = Get-Content research/sky130/two_stage_ota/task9_9/recovery_preflight_20261028/REGRESSION_TESTS.txt
.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider @recoveryTests --junitxml=research/sky130/two_stage_ota/task9_9/recovery_preflight_20261028/regression_NEW.xml
```

每个命令都应检查退出码，失败时停止。不要把纯文件检查的 PASS 当成真实独立验证的 PASS。

## 下一阻塞点

本机缓存缺失已解除。剩余外部条件为独立设备可部署性、实际保管及封存；详见
[部署清单](DEPLOYMENT_CHECKLIST.md)。最终定义仍待独立验证，v3 未采用，Task 10 未放行。
