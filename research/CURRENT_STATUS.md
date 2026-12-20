# CircuitPilot 当前研究状态

更新日期：2026-10-28（Asia/Shanghai）。此文件是当前状态索引，不替换任何历史报告或授权。

本机证据恢复已完成：Task 9.9 历史审计依赖的 10 个临时模型文件已从同 SHA-256 归档恢复，
冻结文件校验重新通过，相关无仿真回归 485 项通过。用户已确认具备独立设备，
具体环境尚不清楚；下一项外部依赖是该设备的只读初查和冻结身份核对。
最终定义仍是“已冻结、待独立验证”，不是 v3 已采用或 Task 10 可运行。

## 当前入口

| 内容 | 入口与状态 |
| --- | --- |
| 本轮恢复证据 | [恢复报告](sky130/two_stage_ota/task9_9/recovery_preflight_20261028/RECOVERY_REPORT.md) |
| 当前文件校验 | [verification_post_regression.json](sky130/two_stage_ota/task9_9/recovery_preflight_20261028/verification_post_regression.json)，PASS |
| 独立设备准备 | [部署清单](sky130/two_stage_ota/task9_9/recovery_preflight_20261028/DEPLOYMENT_CHECKLIST.md)，外部设备尚未验证 |
| 最终定义 | [final_freeze_record.json](sky130/two_stage_ota/task9_9/final_freeze_preparation/final_freeze_record.json)，pending_independent_validation |
| 当前研究门槛 | calibration 0/8、holdout 0/4、实际封存待完成、真实执行另行批准 |
| Task 10 | BLOCKED；现有门禁仍是 v2，不因缓存恢复而解除 |

## 版本与历史解释

本轮开始于 `codex/task9-9-candidate-phase-a` 的提交 `8502fc9`，
原标签 `v0.5-research-baseline` 不变。本轮只新增维护工具、测试、状态说明和校验输出，
不修改冻结代码、模型归档、预算、阈值、种子或历史账本。

最终 benchmark SHA-256：
`b7216a25eaeee3a3f9c31cc3766668889b0719b123a84dae73a1bc1e3d83b29e`。

实现候选 SHA-256：
`56aba2c608d2b1fd69f1d2c4a021c5222e730778c637ffd7f587854a21953471`。

README 顶部的 Task 9.6 状态和本目录旧 `RESEARCH_PLAN.md` 的 Task 1 范围是较早快照；
不要据此认为 Task 9.9 尚未实现，也不要从“实现完成”推断独立验证已完成。
旧报告原文保留，以本索引链接的最新状态记录区分各阶段。

Task 9 的成本降低结论不等于鲁棒可行性提高。Task 9.5 之后的统计修正和工作区判据审查
应与旧报告一并引用。已知开发设计不得充当新定义的独立样本。

## 执行边界

- 本轮真实 ngspice 启动为 0，正式样本生成为 0，真实实验账本初始化为 0。
- B1 仍为 stopped，development_E2E_ready=false，formal_validation_ready=false。
- 不使用 `--generate`、`--execute`，不解封 holdout，不扩大预算或重置墙钟。
- 本轮未推送 GitHub；不提交私钥、口令或 holdout 明文。

下一步只需落实独立设备准备和只读身份核对；采样、封存、真实执行与最终 Task 10 放行
仍按既有顺序和批准边界分别处理。
