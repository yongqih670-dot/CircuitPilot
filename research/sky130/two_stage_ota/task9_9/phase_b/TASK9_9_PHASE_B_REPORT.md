# Task 9.9 Phase B — 受控开发 E2E 收尾报告

结论：**B0 通过；B1 在第 10/12 个主进程按规定停止，未达到完整 development E2E readiness。**
停止原因是中点设计 FF 的 OP 触发冻结的模型范围有效性规则，不是进程错误，
也没有改写为普通性能负例。剩余两个主分析未运行；不修改代码、判据或设计后现场重跑。
本轮只产生 development 数据，没有正式校准、搜索、独立 witness、正式验证或 v3 采纳。
Task 10 保持 BLOCKED；未推送 GitHub。

## 1. B0 修复、测试与未验证事项

版本：`task9_9_development_runner_phase_b_v2` / `task9_9_sqlite_attempt_ledger_phase_b_v2`。
进程句柄取得、PID/账本写入、等待和超时均进入统一异常保护；取消或可捕获异常时，
先尝试有界 terminate → wait(1 s) → 必要时 kill → wait(1 s)，不以写账成功作为清理前提。
原异常及 traceback 保持主因，清理/存储错误另记；确认终止后据实计费，包括终止开销，
不截断为 30 s、不重复计费。无法确认退出则保留预留、unresolved 和费用不确定性并阻断后续启动。
父进程硬退出或无句柄取消的恢复不能把 30 s 预留当作实际耗时或可证明的耗时上界。

原 194 项测试全部通过，新增 26 项全部通过，合计 **220/220**，无失败、错误或跳过。
B0 的两个 XML 均绑定本轮候选，并由进程守卫记录真实 ngspice 启动数 **0**；
原 A/A.1 测试报告和第一次 B0 测试记录均保留，未被新报告覆盖。
回归覆盖等待中断、PID/账本持久化失败、永久写账失败、terminate 失败/等待超时、
kill 后仍无法确认退出、原异常不被清理异常替代、成功清理准确单次计费、
失败清理保留预留且禁止新启动、未知耗时恢复、无句柄取消及独立重试审批检查。
详见 `B0_LIFECYCLE_AND_B1_READINESS.md`、`b0_test_summary.json` 和两个 XML。

B1 的十个真实进程均正常退出，未触发真实 OS 的取消、terminate/kill 或硬退出恢复。
因此异常清理和硬退出恢复仍只有 mock 证据；不能声称已做真实故障注入验证。

## 2. 候选、授权、计划与环境身份

后继身份仍为 implementation candidate，**不是最终实验基准冻结**。物理 requirements、
fitness、拓扑、12 维边界、15 个角点、测量激励、模型范围和容差均未改变。

| 身份 | 值 |
| --- | --- |
| 本轮候选 | `f3213ecb6f923297d31c764d57748bddf1021fcb04b8fe7321e52b399e3dd8bf` |
| A.1 父候选 | `1cab0f37d40fbcdbfa4c4ccb6ce7d3ce433843afe5989378f6ceea54930dbff9` |
| 启动前本地提交 | `5f178087a14fc5ee37c1cd7f2d0948b1fff877be` |
| 原预算计划字节 SHA-256 | `69e87a142e69fae28068fc36b0fbe0cda1a41d13573d43cfba94f7f030b29c1b` |
| 原预算计划语义 SHA-256 | `b72a36afabed25fc2c9414475f474f863ea22de3b234a4ff16249922fb938d36` |
| 独立授权 canonical SHA-256 | `d613297e531954d7a9c90201075c92252dca3a4599295c4bbcd21c3617420eb3` |
| ngspice 可执行文件 SHA-256 | `86c9ea5f645ca919e305639fa7bdb522355364c424d14e197f1ade617feb3453` |

`development_authorization.json` 引用本次直接用户指令，绑定 B0 证据、新候选、runner、
原计划、可执行文件、模型、固定顺序和唯一账本/输出路径；没有覆盖原预算提案的未授权字段。
启动前工作区干净，修复、测试、身份及授权已提交。模型仅作同字节 ASCII 缓存准备及证据复制，
通过文件哈希检查环境，没有未计费的版本查询或额外冒烟仿真。

唯一账本为本目录 `development_ledger.sqlite3`，唯一输出根为 `runs/`。
全部串行启动均通过 DevelopmentRunner；未另建账本、绕过计量或直接调用 ngspice。
详细 executable/model/设计参数身份见 `environment.json`，父版本完整关联见候选 YAML。

## 3. 实际执行与停止证据

TT = TT / 1.80 V / 27°C；FF = FF / 1.98 V / −40°C。
每行 process_calls=1、退出码=0、process_status=success、已确认终止；费用为观测到的进程耗时。
“valid”表示证据可评价，**不等于性能或全 PVT 可行**。所有 run_id 下都有独立原始网表和输出目录。

| 序号 | run_id | 设计 / 角点 / 分析 | 评价有效性 | 秒 |
| --- | --- | --- | --- | ---: |
| 1 | `ee4b330e9dbb4b36a80fe9df511c0aa4` | best / TT / OP | valid | 1.656 |
| 2 | `b444f56f55b446db98e0d3505a6fed05` | best / TT / AC | valid | 0.875 |
| 3 | `7be5385da24e411bac2b7df1eebde3bc` | best / TT / transient | valid | 0.875 |
| 4 | `87f63a67bb5f4e4db179b2f6c65f1ac7` | best / FF / OP | valid | 0.782 |
| 5 | `652a618018564915a280a8f9be902e7d` | best / FF / AC | valid | 0.750 |
| 6 | `5a758683a252412db5b9b78fb9bb54d4` | best / FF / transient | valid | 0.828 |
| 7 | `fa7187e801e043a1af61ffe106e233a9` | midpoint / TT / OP | valid（含实测负例） | 0.844 |
| 8 | `6de56368fc99470c8648bf1719b67ded` | midpoint / TT / AC | valid | 0.796 |
| 9 | `48ef0c09fe2d41b5b2e0d2529bdde6de` | midpoint / TT / transient | valid | 0.812 |
| 10 | `c0045932725b4e9e96b305fa9bcd79a6` | midpoint / FF / OP | model_invalid | 0.735 |

第 10 次的 `second_load` PFET：D=0.026662436276550294 V，G=0.725 V，
S=B=1.98 V；外部带符号 VDS=−1.9533375637234496 V，模型归一化 VDS=+1.9533375637234496 V。
冻结的 PFET 外部 VDS 范围为 [−1.95, 0] V，超出 **0.0033375637234496214 V**。
身份、温度、VDD、内部向量、PFET 坐标和原始文件解析检查通过，但 `op_model_range_valid=false`。
保存的 parser measurement_status=parsed；评价 measurement_status=invalid，evaluation_status=model_invalid，
constraints={}。可读到的电压/功率只保留为诊断，不能用于有效物理惩罚或可行分类。
此模型支持范围越界不等价于实际损坏、零电流或数值仿真失败。

停止记录为 `development stop: model_invalid`。midpoint / FF 的 AC 和 transient 未启动；
没有调整 1.95 V 范围、套用饱和容差、改变任何物理规则或现场修正后重跑。

## 4. 两个设计的评价状态（只限开发子集）

| 设计 | 开发执行状态 | 基准评价有效性 | 覆盖 / 最终可行性 |
| --- | --- | --- | --- |
| 已归档 development best | subset_complete（选定两角点的 6 分析） | valid | partial / undetermined |
| 冻结物理中点 | stopped_invalid（TT 完成，FF 仅 OP） | model_invalid | partial / undetermined |

best 在所测 TT、FF 的全部功能/器件硬检查通过；只是已知 development_sample 的局部正例。
midpoint 在 TT 的输出 0.02494801094269239 V < 0.1 V，且 second_stage.model_saturation 不满足；
它们是有效测量的负例，分别记录 output_low=0.7505198905730761、饱和二元违反=1。
该负例未阻止继续原顺序，也未引发调参；FF 的模型无效性则按停止规则中止。

| 开发设计 / 角点 | gain dB | UGF MHz | PM ° | power mW | output V | SR+ / SR− V/µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| best / TT | 74.678345 | 2.764936 | 83.041109 | 0.169407 | 1.157938 | 1.454725 / 1.357949 |
| best / FF | 58.817429 | 2.703313 | 85.716745 | 0.443072 | 0.210723 | 1.432260 / 1.358089 |
| midpoint / TT | 29.998083 | 9.676600 | 51.013955 | 0.129356 | 0.024948 | 14.013321 / 19.980942 |

三份完成的 transient 均保留 2024 个同步 native samples，覆盖 0–4 µs，无 linearize/插值；
所有保存采样点的模型范围检查通过，不声称证明采样点之间的连续时间行为。
OP 与 AC 各有自身偏置节点和内部模型向量证据；AC 的额外显式 OP 单独计入分析次数。
局部角点记录的 complete/feasible 字段仅描述该角点，不代表完整 15 角 PVT。
其余 13 个角点/设计是计划明确未安排，不是意外丢失的文件；FF 中点两个分析因停止而未执行。
全局 `full_15_corner_PVT_complete=false`、`exact_full_robust_violation=null`、independent_witness=false。
本轮候选评价未替换 v2 分类，旧 v2 12/15 和历史性能 15/15 记录保持原样。

## 5. 预算、账本与原始证据

| 分项 | 实际使用 | 授权上限 |
| --- | ---: | ---: |
| 设计 / 计划内设计—角点评估已启动 | 2 / 4（仅 3 完成全部分析） | 2 / 4 |
| 主进程 / 总计费进程 | 10 / 10 | 12 / 14 |
| OP（4 个独立 OP + 3 个 AC 内显式 OP） | 7 | 10 |
| AC / transient | 3 / 3 | 5 / 4 |
| 累计进程耗时 | 8.953000000095926 s | 420 s |
| 本轮执行墙钟（首次启动意图至停止汇总） | 10.670879602432251 s | 1800 s |
| 单进程最大耗时 | 1.6560000000754371 s | 30 s |
| 重试 / 自动重试 | 0 / 0 | 2 / 0 |

没有超限或费用偏差，启动数=计费次数=已对账次数=10；未决运行预留为 0 s，
has_fee_uncertainty=false、has_start_uncertainty=false、budget_verified=true。
未使用的两个主分析不再执行；两次 host-I/O 重试储备未获逐次授权、未使用且不可转用。
预留不是免费重试，也不是继续执行许可。

原始网表、完整日志、OP/AC/native transient 输出、raw manifest、解析与评价结果、
模型副本、SQLite 账本及 JSON 导出均已保存；清单 `evidence_manifest.json` 给出字节数和 SHA-256。
新增输出通过本目录限定的 Git attributes 禁止换行转换，未改变此前 B0 文件的 attributes。
`development_evidence.zip` 另封存原始字节快照及内置 SNAPSHOT_MANIFEST.json，
保护已提交的授权/环境等元数据免受跨平台 checkout 换行差异影响；外层清单另记录 ZIP 的哈希。
`development_results.json` 是实际逐次执行与每个设计评价的机器可读汇总，
`evidence_reconciliation.json` 是独立的无仿真收尾对账记录。

只读核验结果：原清单 99 个文件哈希一致；10 个模型副本一致；全部 10 次原始输出重解析、
重新评价与已存结果完全一致；SQLite integrity_check=ok，53 条事件哈希链、事件快照、
账本导出及费用一致，数据库只读审计前后 SHA-256 相同。
1369 个历史保护文件和 32 个 A/A.1 记录字节哈希一致；B1 后候选代码身份不变。
此回放只验证归档与实现一致性，不是新的独立物理实验或正式基准验证。

## 6. 完成状态与后续边界

B0 及允许范围内的受控执行/停止/证据归档已完成；B1 没有完成全部开发检查，
development_E2E_ready=false，formal_validation_ready=false。
因此尚不能据本轮宣称具备进入正式验证阶段的条件。
可讨论的具体阻塞只有冻结模型范围下中点 FF 的实测越界；不能推论可行域为空，
也不能为使中点通过而放宽模型范围或重新设计。
任何后继候选、修复重跑、物理规则/预算变更或正式验证都需另行明确批准。
本轮完成后仅做本地证据提交并停止；结果提交号见 Git 记录和交付消息。
GitHub 未推送，v3 未采用/正式冻结，Task 10 继续 BLOCKED。
