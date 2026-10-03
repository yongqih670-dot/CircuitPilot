# 将来真实执行入口（当前未获批准，不运行）

先完成正式样本、用户密文及封存确认；在新实际授权中绑定 `pre_execution_state.json` 的
完整 binding、session_id、final_freeze_record_path 及实际 fixture+calibration item hashes。
新授权的 purposes 至少包含 fixture_calibration、ota_calibration；不改原模板。
若身份/环境不同，停止报告，不更新哈希视作已获批。

下面仅是**将来另行批准后**的命令示例。当前未运行、不得现在复制执行：

```powershell
.venv/Scripts/python.exe -B scripts/task9_9_calibration.py --execute --authorization NEW_ACTUAL_AUTHORIZATION --samples research/sky130/two_stage_ota/task9_9/final_freeze_preparation/fresh_calibration.json --includes research/sky130/two_stage_ota/task9_9/final_freeze_preparation/model_includes.json
```

真实 session 的全局 10800 s 从 Ledger 创建时开始计，包含准备、人工审查和等待。
开始之前须确认用户能够在同一窗口参与审批；不提前初始化 Ledger，不允许新建替代 Ledger 重置时间。
使用已准备的唯一 ledger/output 路径，串行执行，不增加额外 smoke/version 进程。
重试、模型局部拒绝和审查使用旧 successor 的既定模板在**新记录**中逐次填写真实证据与批准，
分别交给原入口 `--retry-record`、`--model-clearance-record`、`--review-record`；未批准不继续。
只允许已确认临时 host-I/O 的单次相同输入重试；失败与重试均计费，预留不转用。

holdout 密文现在不解密；只有充分 calibration 覆盖、费用核实、无全局异常、封存完整、
冻结身份不变及用户单独开启批准均满足，才由用户解密并按原入口
`--purpose ota_holdout --holdout-open-record NEW_OPENING_RECORD` 继续**同一**账本。
未暴露前的 item hashes、明文承诺与用户开启记录必须一致；当前未填 approved。

之后门禁没有删除：独立 discovery → fresh Full witness → positive Hierarchical →
六邻域 paired Full/Hierarchical → 自然可获得时边界检查 → Task 10 单独审批。
最终定义冻结和校准准备均不替代这些门禁，不构成 v3 正式采用。
