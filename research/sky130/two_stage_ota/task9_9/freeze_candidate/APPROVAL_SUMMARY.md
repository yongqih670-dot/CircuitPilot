# Task 9.9 最终冻结与校准审批摘要

结论：**具备申请最终定义、身份冻结及校准执行审批的条件**。这不是已批准冻结、v3 采用或实验验证结论。本轮真实 ngspice 新启动数 **0**，正式 OTA calibration/holdout 样本生成数 **0**；Task 10 保持 BLOCKED，未推送 GitHub。

候选身份：`fcd8eef774cb61d2a61dacd7112f46fcdbd144770077829e87523de3053f0f01`。完整绑定见 `freeze_candidate_manifest.json`；最终获批 hash 仍为 null。父版本、物理判据、拓扑、边界、15 角、激励、模型范围及性能阈值不变。A/A.1/B0/B1/B2 保留；B1 仍 stopped、两个 readiness=false，旧账本和余额不可复用。

验证：原有 220 + B2 35 + 新增 123 项全部通过，共 **378 项**；1536 个受保护文件及 B2 的 10 个归档文件核验一致。证据见 `readiness_verification.json`。mock/合成测试不是独立校准或真实 OS 故障注入；早期检查记录及修正说明保留。

请下一步明确批准以下事项（当前均未批准）：

1. **最终定义与身份**：按 `final_definition_template.json` 新增获批冻结记录，不额外删改硬条件，不改写 proposal。
2. **执行契约**：批准 `execution_contract.json`。Full 有效失败继续，Hierarchical 可停候选；模型拒绝仅在独立授权及全部可靠性门禁通过时允许继续其他固定候选。未知系统性问题和解析/坐标/身份/完整性/费用异常全局停止。OTA 越界没有独立清理记录时仍保守停止。
3. **生成与封存**：18 个固定探针、8 个新 OTA calibration、4 个 sealed holdout；种子 9909001/9909002，冻结映射及完整排除注册表。最终冻结后才生成；重复/派生样本停止，不按结果重抽。用户/独立保管人持有 holdout 密钥，开启另行批准。
4. **分阶段预算**：批准 `calibration_holdout_plan.json` 中的校准额度；holdout 开启/执行仍须独立记录。

| 阶段 | 主进程 / 最大含保留重试 | 累计仿真上限 | 分项墙钟 |
|---|---:|---:|---:|
| 18 探针 | 18 / 19（1 OP） | 180 秒 | 900 秒 |
| 8 OTA calibration | 360 / 361（1 AC） | 2400 秒 | 5400 秒 |
| 4 sealed holdout | 180 / 181（1 transient） | 1020 秒 | 3600 秒 |

合计主进程 **558**，最大 **561**；OP≤380、AC≤181、transient≤181。累计仿真 **3600 秒**，全局墙钟 **10800 秒**，单进程 **30 秒**。保留不可转用；自动重试=0，临时 host-I/O 重试逐次批准。窗口包括人工等待，不重置账本延长。

待批的接受规则：每个 OTA 分区覆盖全部 **45 个有效角点—分析单元**，至少一个完整模型有效 Full 案例（性能负例也可）；其他病例可可靠模型拒绝并关联 not_run。18 个探针预期检查须全通过。不要求性能正负例比例；全拒绝/覆盖不足只能报 insufficient，不补样、调阈值或追加预算。

尚未实测：新增模板实际导出、真实 OS 异常清理、独立全 PVT 覆盖；holdout 保管/开启也未完成。

后续门禁无删除：calibration → sealed holdout → 独立 discovery → fresh Full witness → positive Hierarchical → 六邻域 Full/Hierarchical → 自然边界检查（可获得时）→ Task 10 单独审批。旧 7140 进程总提案不启动、不承接授权；当前开发 best 不能替代任何独立 witness 或正式算法实验。

本地提交后停止，等待明确审批。详细计划与旧→新门禁对应表见 `CALIBRATION_AND_HOLDOUT_PLAN.md`；实现/异常契约及身份清单说明见 `EXECUTION_AND_FREEZE_REVIEW.md`。
