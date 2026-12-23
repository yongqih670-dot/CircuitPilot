# CircuitPilot 版本与研究索引

## 从哪个版本开始

- **继续开发**时从最新 `main` 分出新分支。需要固定复核环境时选 `milestone/reproducibility-20261220` [229e9fad](https://github.com/yongqih670-dot/CircuitPilot/commit/229e9fad4c0280d974ff6df62c51396e1fc7ba3e)，它包含检出规则、恢复记录和两项离线复核工具。旧分支只保留了截至相应阶段的材料。
- **复现标称 OTA** 时选 `baseline/task7-ota-full` [f3419d8f](https://github.com/yongqih670-dot/CircuitPilot/commit/f3419d8f44e3f0c923f7f7671f716dbb2a847dc2)，以 Full-only 为基线。若要比较分层策略，使用下表 Task 8 的同一预算组，按[统计修正](../research/sky130/two_stage_ota/task9_5/STATISTICS_CORRECTION_REPORT.md)解释结果。
- **复查 15 角 PVT** 时先选 `milestone/task9-5-integrity` [9cead3f9](https://github.com/yongqih670-dot/CircuitPilot/commit/9cead3f98bfe62609141fb93d39bbb59d290e2d0) 查明 v2 判据。Task 9 的成本数据沿用当时的工作区判据，不能直接给 v2 计分。
- **核对待验证定义**时选 `milestone/task9-9-definition-freeze` [b55ef79b](https://github.com/yongqih670-dot/CircuitPilot/commit/b55ef79ba0f4442053a6853e5b351f4d9a04f16d)。这是定义冻结点。后续准备和恢复记录在[冻结报告](../research/sky130/two_stage_ota/task9_9/final_freeze_preparation/PREPARATION_REPORT.md)与[当前状态](../research/CURRENT_STATUS.md)中。

## 原有分支与主线

以下以整理前的 `main` [229e9fad](https://github.com/yongqih670-dot/CircuitPilot/commit/229e9fad4c0280d974ff6df62c51396e1fc7ba3e) 为参照，按 Git 父提交追溯。12 个分支的端点均可从该提交到达，无分支独有提交。“落后”只计参照可达而该端点不可达的提交数，后续文档提交不计入。

| 原分支 | 当时端点 | 落后 | 阶段与证据 |
|---|---|---:|---|
| `main` | [229e9fad](https://github.com/yongqih670-dot/CircuitPilot/commit/229e9fad4c0280d974ff6df62c51396e1fc7ba3e) | 0 | 工程与研究集成，含[换机复核](reproducibility/README.md) |
| `agent/automatic-optimization` | [36aa4d14](https://github.com/yongqih670-dot/CircuitPilot/commit/36aa4d14c0fcc869eb48a58688cad8ea6a5fac2d) | 106 | [v0.5-research-baseline](https://github.com/yongqih670-dot/CircuitPilot/tree/v0.5-research-baseline) 自动优化与[就绪审计](../RESEARCH_READINESS_REPORT.md)，保留原标签 |
| `research/failure-aware-pvt-optimization` | [e8e2d265](https://github.com/yongqih670-dot/CircuitPilot/commit/e8e2d265dd53f630601c1135aa0b0d78f5142da8) | 73 | Task 1–6，统一实验、传统方法、共源与 SKY130 差分基准，至 [OP 筛选](../research/sky130/differential_amplifier/TASK6_PHYSICS_AWARE_REPORT.md) |
| `codex/task7-two-stage-ota` | [f3419d8f](https://github.com/yongqih670-dot/CircuitPilot/commit/f3419d8f44e3f0c923f7f7671f716dbb2a847dc2) | 68 | [Task 7](../research/sky130/two_stage_ota/TASK7_TWO_STAGE_OTA_REPORT.md) 两级 OTA，40 个正式单元、2,000 个候选、6,000 次进程启动 |
| `codex/task8-hierarchical-ota` | [fbe0d023](https://github.com/yongqih670-dot/CircuitPilot/commit/fbe0d023555f715dd47fa4af6826316e10cdd3bf) | 57 | [Task 8](../research/sky130/two_stage_ota/task8/TASK8_HIERARCHICAL_EVALUATION_REPORT.md) 标称 OTA 分层对照 |
| `codex/task9-pvt-robust` | [904ad7fd](https://github.com/yongqih670-dot/CircuitPilot/commit/904ad7fd100a24ba7bac049465e07a8b43a49a9f) | 34 | [Task 9](../research/sky130/two_stage_ota/task9/TASK9_PVT_ROBUST_OPTIMIZATION_REPORT.md) 15 角 PVT，等时间结果采用 [1c90628b](https://github.com/yongqih670-dot/CircuitPilot/commit/1c90628b0dce6fc79e5563e40aec1a0eb1b61b39) 的逐分析预算修订 |
| `codex/task9-5-integrity` | [9cead3f9](https://github.com/yongqih670-dot/CircuitPilot/commit/9cead3f98bfe62609141fb93d39bbb59d290e2d0) | 22 | [Task 9.5 决策 C](../research/sky130/two_stage_ota/task9_5/DECISION_FOR_TASK10.md)，修正工作区语义，未找到 15/15 可行设计 |
| `codex/task9-6-phase-a` | [55d2f734](https://github.com/yongqih670-dot/CircuitPilot/commit/55d2f73439e135fa98fe78ec33f51594121c3400) | 21 | [Task 9.6 A](../research/sky130/two_stage_ota/task9_6/PHASE_A_CLOSEOUT.md) 冻结诊断方案，设置 Task 10 门禁 |
| `codex/task9-6-phase-b` | [c4fc822c](https://github.com/yongqih670-dot/CircuitPilot/commit/c4fc822c08b8fddea06ce6add75848529f9e97b8) | 17 | [Task 9.6 B](../research/sky130/two_stage_ota/task9_6/DECISION_AFTER_TASK9_6.md) 九组完整矩阵最高 12/15，不足以证明可行域为空 |
| `codex/task9-7-phase-a` | [a2abdb50](https://github.com/yongqih670-dot/CircuitPilot/commit/a2abdb50e3d93d411d64ad2ae36b866246955ee5) | 16 | [Task 9.7 A](../research/sky130/two_stage_ota/task9_7/TASK9_7_EXECUTION_PLAN.md) 工作区校准预注册，尚未仿真 |
| `codex/task9-7-revision-2` | [01dc75db](https://github.com/yongqih670-dot/CircuitPilot/commit/01dc75db99d6edc01709a9c934009426cf905efd) | 10 | [9.7 受控恢复](../research/sky130/two_stage_ota/task9_7/revision_2/recovery/RESULTS_AND_DECISION.md) 后仍保留 v2。端点已含 [9.8 性能导向候选提议](../research/sky130/two_stage_ota/task9_8/DECISION_AFTER_TASK9_8.md) |
| `codex/task9-9-candidate-phase-a` | [229e9fad](https://github.com/yongqih670-dot/CircuitPilot/commit/229e9fad4c0280d974ff6df62c51396e1fc7ba3e) | 0 | Task 9.9 A 之后仍有更新，包含开发停止、定义冻结、[8502fc99](https://github.com/yongqih670-dot/CircuitPilot/commit/8502fc991fb2f393c4fc3fc01984ab43ad6a7c5b) 采样前准备及后续复核材料 |

[PR 1](https://github.com/yongqih670-dot/CircuitPilot/pull/1) 已合入 `main`，源端与 v0.5 标签同点。[PR 2](https://github.com/yongqih670-dot/CircuitPilot/pull/2) 核对时仍为开放草稿，目标为 `agent/automatic-optimization`。标题写到 Task 4，源端已含 Task 6。其提交已在主线历史中，复现无需合并该 PR。

## 如何读对照结果

[离线复盘](reviews/2026-12-13/README.md)给出了按方法与种子配对的计算口径。以下顺序均为 Full 在前、筛选或分层在后。

| 对照 | 观测 | 限制 |
|---|---|---|
| Task 6 等逻辑 AC 预算 | 完整随访成功 28/40 与 37/40。共同上限 92 次 AC 时，等待首个可行设计的限制平均成本为 76.10 与 34.74 | 整轮墙钟时间中位数由 75.52 增至 267.13 秒。[勘误](../research/sky130/two_stage_ota/task9_6/STATISTICS_CORRECTION_ADDENDUM.md)解释了截断点 |
| Task 8 标称 OTA | 等候选成功 5/40 与 3/40，等时间上限 4/40 与 10/40 | 预算改变会改变结论，汇总收益也因算法而异 |
| Task 9 原判据 | 等候选时每组 800 条记录，配对 ngspice 时间节省中位数 97.87%。等时间上限两组均 0/40 | 120 条影子复核没有真实正例，无法估计正例保留率 |

**恢复时先检查证据。** Task 9.7 曾在退出码为 0 时缺少 OP 文件，须同时检查日志、必需输出和数值。Task 9.9 [开发复核](../research/sky130/two_stage_ota/task9_9/phase_b_2/DEVELOPMENT_EVIDENCE_CLOSEOUT.md)记录了中点 FF 在 OP 阶段超出模型范围后停止。该点不能作为有效物理负例。正式 calibration 0/8、holdout 0/4，独立设备和封存待核验，v3 尚未采用，Task 10 仍关闭。

## 后续分支约定

| 新工作 | 对应旧记录 | 使用方式 |
|---|---|---|
| `feature/*` | `agent/automatic-optimization` 中的工程实现 | 从主线开发工具和修复，记录回归结果 |
| `research/*` | 现有 `research/` 与 `codex/task*` 的冻结协议、正式报告 | 固定基准、预算、种子及证据，判据变动另立版本 |
| `exp/*` | 9.7 A、9.9 开发阶段等探索记录 | 标明假设和停止条件，独立验证前与正式结果分列 |
| `archive/*` | 9.7 失败预检、9.9 停止账本等历史记录 | 需要单独保留失败路线时使用，保留原始证据及排除理由 |

上述用途按工作内容划分。同一旧分支可跨多个阶段，原名和历史均保留。
