# Research Task 9.9 Phase A.1 — 修复与开发执行器就绪报告

结论：**具备申请原小预算开发仿真的条件，但尚未获批或执行真实仿真。**
本轮真实 ngspice 启动数 **0**，没有版本查询进程、校准、witness 搜索、
正式验证或优化搜索。不采用 v3，不推送 GitHub；Task 10 仍 BLOCKED。

## 修复及证据

| 问题 | 必要修复 | 回归证据 |
| --- | --- | --- |
| 缺失输出覆盖已知进程失败 | 优先保留 timeout、非零退出及完整日志错误的 simulation_error；缺失、空文件、损坏、非有限输出单列 evidence_issues；StageAttemptError 携带可计费原始尝试 | 五种指定失败组合、部分损坏输出、exit=0/PPerror 后续成功、成功但输出缺失 |
| 费用字段未严格校验 | 显式整数次数/有限非负时间契约；拒绝 bool、负数、非整数次数、非法类型、缺失、NaN/Inf/溢出；真实费用须经持久化账本核对 | 正常/边界/非法值、账本错费/遗漏/重复、解析器改费、假账本冒充真实数据 |
| 混合反馈被误当统一全序 | 保留 pair-dispatch 局限并加入循环反例；DE 默认绑定 Hierarchical 模式，拒绝 Full 混入；新 checkpoint 版本检查模式/身份 | A<C<B<A 反例、默认 rand1bin 拒绝 Full、恢复时拒绝换模式 |

失败证据不补为物理指标、惩罚或可行结果。异常处理、各独立状态、费用和
信任边界见 `EXECUTION_AND_EXCEPTION_CONTRACT.md`。原物理约束、全局边界、
拓扑、模型范围、15 角点、激励、规格和 exact fitness 公式均未改动。
Full 模式中不完整/无效反馈的 fallback 仍是启发式；本轮没有宣称解决一般
混合反馈优化，也没有回放后声称历史优化选择被改变。

## 执行器、账本与恢复

新增 versioned runner/accounting 模块；授权必须独立绑定新候选、原计划的
字节/语义哈希、批准记录和后端域。未批准时连直接真实后端启动入口也被
阻断。预算提案及其中 `awaiting_user_approval` 字段原样保留。

SQLite 原子预留、FULL 持久化和哈希链追加事件先于启动；每次 UUID/独立
目录，输出仅属于当前 cwd。AC 的额外显式 OP 纳入计数。次数、三类分析、
累计时间、墙钟、超时和非转用重试分开检查。失败落账，解析失败不退费；
未知进程状态保持 30 秒预留并阻止再次启动；确认恢复幂等，未知运行时按
全额超时保守计费并标明依据。账本损坏/冲突/非法计量使执行停止。

仅已确认临时 host-I/O 错误允许显式、同输入、新 run_id 重试；不自动重试，
不把语法、解析、timeout 或模型错误改名为 host-I/O。合成测试覆盖全部
14 次尝试（12 primary + 2 retry）的账本对账，及两种设计的四角开发完成。
这是 fake/mock 控制流证据，不是 14 次真实仿真或新的测量性能结果。

原预算不扩大：**14 processes / OP≤10 / AC≤5 / transient≤4 / 420 s / 1800 s /
timeout 30 s / retry≤2 / automatic retry=0**，2 designs、4 corner evaluations。
未启动的明确失败实际费为 0，但其预留槽保守消耗；不用于抵扣或转用。
终止开销若导致超过 30 秒，如实计费并停止，不截断或静默延长。

`development_execution_status` 与 benchmark coverage/feasibility 分开；完整
开发子集仍不是 full 15-corner complete/feasible 或独立 witness。计划未运行
角点与计划内缺失分析分别列出；失败/被替代尝试自动从账本计入，不能遗漏。

## 验证结果与未验证项

- 原 Phase A 的 **92 项测试复跑：92 passed，0 failures，0 errors**。
- 新增 A.1 **102 项测试：102 passed，0 failures，0 errors**。
- 合计 **194 passed**；两份最终 XML 独立归档，绑定本页候选身份，原 Phase A
  的 XML/报告/计划/身份没有覆盖。各 XML 哈希见 `verification_summary.json`。
- 原 1369 个历史/冻结文件逐字节检查通过；原 Phase A 19 个记录文件哈希检查
  通过。原 builder 对已有 Phase A 记录禁止覆盖，A.1 builder 只写新目录。
- Task 9.7 归档回放核对 **4018** 个成员；v2 仍 **12/15**，归档性能仍 **15/15**，
  已存 OP 模型范围记录 **105**。这些是历史回放，不是本轮新增物理验证。
- 开发中修正了一处已知参数 JSON 序列化哈希约定；一次中间运行有 SQLite
  线程归属清理错误（95 项通过、1 teardown error），中间 XML 单独保留。
  最终身份下两组测试均无错误。未更改历史参数或费用。

尚未验证真实 ngspice 的命令语法、实际内部向量/PFET 坐标、native trace 与
输出精度/解析 E2E，以及真实 OS 超时/中断确认和断电持久化行为。单元测试
不能替代这些检查；host observer 是受信接口，不声称已实现通用真实 OS
自动恢复。四角开发本身也不构成完整 PVT、可行点或正式基准验证。

## 身份与提交

新 implementation candidate：

`1cab0f37d40fbcdbfa4c4ccb6ce7d3ce433843afe5989378f6ceea54930dbff9`

父候选：`63530d171928329753f49a86aca57876e19afdf03d09c106a7fb4f3b2d03b77d`；
父提交：`962e8b6ab8948d2557dc7050e151d39e85541a53`。
requirements 和 exact fitness 哈希保持不变；validity/partial-control 哈希
及实际代码身份重新生成。原候选仍作为历史身份保留，不再用于声称修订代码
与旧实现完全相同。新身份不是最终实验基准冻结，formal/development approval
均为 false，final benchmark hash 为 null。

v2 哈希仍为 `8f622a92370e33ea6f608d7a31077096b8188b868dc070cebbf3ce67f9059708`。
开发计划 SHA-256 仍为
`69e87a142e69fae28068fc36b0fbe0cda1a41d13573d43cfba94f7f030b29c1b`；
其 canonical hash 为
`b72a36afabed25fc2c9414475f474f863ea22de3b234a4ff16249922fb938d36`。

本报告、代码、测试和新身份纳入同一本任务限定的本地 Git 提交；提交号见
最终交接，或 `git log -1 --format=%H -- research/sky130/two_stage_ota/task9_9/phase_a_1`。
本地提交不代表 GitHub 上传；**本轮不推送**。

## 停止与后续批准

停在无仿真就绪状态。下一步仅可申请原 proposal 的开发预算，并为上述新
候选建立独立、明确的真实开发授权记录，先提交授权，再启动受控开发检查。
不能从本轮测试、Task 9.7 授权或 recommendation 推导出开发批准。若开发检查
遇到原协议停止条件，应保留证据并停止，不改变物理规则或追加预算。
正式校准、独立 witness、实验基准冻结、Task 10 及 GitHub 推送均仍需另行授权。
