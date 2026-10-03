# Task 9.9 最终冻结与执行前准备

结论：**部分完成；停止在正式采样之前，等待用户落实独立设备准备及封存流程。**
最终定义已获批冻结为“待独立验证”，不是 v3 adopted、独立校准通过或 Task 10 ready。

## 身份与保护

- 审查基线：`89559d28fe684b085733b59ff03f32882ce0ab73`。
- implementation candidate：`56aba2c608d2b1fd69f1d2c4a021c5222e730778c637ffd7f587854a21953471`，未变。
- final benchmark：`b7216a25eaeee3a3f9c31cc3766668889b0719b123a84dae73a1bc1e3d83b29e`。
  它是实际 `definition` 的规范 JSON SHA-256，不是复制 candidate hash。
- 冻结时刻：2026-10-03 22:05:41 +08:00；冻结先行提交：
  `b55ef79ba0f4442053a6853e5b351f4d9a04f16d`。任何正式采样均未发生。
- 原 378+46=424 项测试的记录、候选/环境/模型/计划身份只读核对一致，未重写或用新测试覆盖。
  既有保护清单 1536 个文件、B2 10 个文件、父版本归档 50 个文件核验一致。
  完整 pre-task 字节核验结果见 `final_preparation_verification.json`。
- B1 ledger 原 SHA-256 `283dd9ae…c68f78c7`；仍 `stopped`，两项 readiness=false。
  未恢复、重置、使用余额或清除 halt。旧 proposal 模板和冻结计划的未授权字段全部保留。

## 历史排除登记

检索完整 two-stage OTA 树（含 Git 忽略运行数据）及 Task 7/9.5/9.6/9.7 的 OTA 运行目录，
逐个解析 JSON/JSONL、CSV、YAML、gzip、ZIP 中的相应成员、原始七器件网表及 immutable 只读 SQLite。
模型 staging 与父归档重复副本不提供新参数，采用已冻结模型/父归档身份保护；Tasks 1–6 的
RC、共源与五管差分放大器不是本十二维七管 OTA，测试临时目录也不作为实验样本。
完整检索范围及每个文件/归档成员哈希保存在 `historical_registry_coverage.json.gz`。

检查 155,104 个来源；恢复 458,721 条参数来源记录，439,575 条为重复来源记录。
登记 19,146 个规范参数哈希，其中 9,607 个完整精度点，9,539 个额外网表舍入表示；
**不是 19,146 个独立实验设计**。舍入表示按既定 canonical_parameters 登记并纳入排除，
不改变映射、近邻规则或物理边界。

初次扫描无解析/参数错误，但 98 处引用缺少完整精度中点参数，因此原登记诚实保持 incomplete。
新增补充登记使用原 B1 `development_designs()` 的冻结物理中点公式，结果哈希精确匹配全部
98 处引用；剩余未知引用=0，source_errors=0，完整性据此计算，不是手写 complete=true。
保留初次扫描，新增 `historical_registry_completeness.json` 和带完整参数的
`forbidden_parameters.json.gz`。大 JSON 原文保留在本地；Git 保存无损 gzip 与原文/解压哈希。
ZIP 无嵌套 ZIP；CSV 无十二参数字符串分列的未解析格式。每点仍带 historical/development 来源，
未改标为独立样本。

## 实际准备状态

- 用户确认本人保管、独立设备、age 公钥加密、私钥仅留该设备。
  真实设备准备/工具身份尚待确认；没有密钥、明文 holdout 或封存证明。
- 正式 calibration=0/8；holdout=0/4；密文/封存=未收到。未调用冻结 Sobol 生成函数。
  新包装器仅进行 review 与合成门禁测试；设备准备后才按已有条件授权正式生成。
- 新 session：`task9_9_independent_64612c86a8b84e049d0719f282c2a22e`。
  固定 ledger/output 路径见 `pre_execution_state.json`，两者均不存在，真实 ledger 未初始化。
- 25 个 include/pm3 文件复制到本任务新 staging 目录，字节与冻结来源相同；五工艺 include 检查通过。
- 18 个既定器件/支路 item hashes 已准备。8/4 OTA 的实际 item hashes 等待正式样本和用户承诺，
  没有用已知设计、模拟身份或占位哈希冒充完成。角点和 OP→AC→transient 顺序已固化。
- 执行授权记录仍 `proposal_only`，real_simulation_authorized=false；holdout 开启、重试、
  异常或候选局部模型拒绝均没有自动获批。

## 测试与尚未验证项

新增合成/无仿真集成测试 **36 项通过**：恢复/去重/旧中点身份、舍入与边界映射、压缩一致性、
模型字节等价、固定路径未初始化、实际请求绑定、未授权执行阻断、原设备/仓库 holdout 阻断、
文件不可覆盖、review 不调用生成器。初次测试的收集路径错误和随后 renderer 调用签名错误
已修正，仅涉及新测试；其失败记录与 22 项中间通过记录均保留，最终 36 项记录另存。

尚未实测：独立设备运行环境、正式 Sobol 分区的实际排除检查、age 加密/私钥保管/解密能力、
密文与用户封存确认、最终实际 OTA item hashes、真实校准执行及 holdout 开启。
新测试不冒充正式 calibration/holdout 或真实环境验证。

## 下一步（无新增研究阶段）

1. 用户按 `CUSTODIAN_HANDOFF.md` 准备独立设备，并只回传非敏感 readiness。
   不重复要求批准已经冻结的定义。条件满足后先生成 8 calibration，再由用户隔离生成并加密 4 holdout。
2. 核验并本地提交分区身份、承诺、密文及用户封存确认；随后补齐实际 item hashes。
3. 用户单独批准限定真实执行预算与固定路径，并确认能在同一墙钟窗口内参与必要审批。
   主进程 558（OP378、AC180、transient180）；含不可转用的三个重试预留最多 561
   （OP380、AC181、transient181）。累计 3600 s，单进程 30 s，全局墙钟 10800 s。
   各阶段 900/5400/3600 s 及模拟时间 180/2400/1020 s 不变，automatic_retry=0。
   **全局墙钟从真实 ledger 创建起计，包括人工等待，不能重建 ledger 或重置阶段时间。**

将来独立授权后唯一真实入口为 `scripts/task9_9_calibration.py`，使用新增真实授权、实际
calibration 文件和本任务 `model_includes.json`；具体命令及门禁见 `FUTURE_EXECUTION.md`。
本任务没有使用 `--execute`，没有初始化会话。真实 ngspice 新启动数 **0**；GitHub 未推送；
v3_adopted=false，Task 10 继续 BLOCKED。
