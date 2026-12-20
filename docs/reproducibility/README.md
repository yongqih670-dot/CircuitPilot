# CircuitPilot 换机复核

本指南对应 2026-12-20 整理的研究快照。Git 仓库提供源码、配置、冻结报告、汇总表、
选定的原始证据、排除登记和复核脚本。完整运行日志另有 8 个外部 ZIP，
合计 1,354,216,772 字节，包含原实验机路径，不随 Git 克隆分发。

## 1. 复核已发表在仓库中的结果

使用 Python 3.10 或更高版本。Windows 建议在短路径下克隆，例如 `C:\work`。
不要混用旧工作区或 GitHub 自动生成的源码 ZIP。Git 的检出规则会恢复冻结时的换行符，
直接解压源码包可能使 SHA-256 不匹配。请勿重新格式化研究数据。

```console
git clone -c core.longpaths=true https://github.com/yongqih670-dot/CircuitPilot.git
cd CircuitPilot
git rev-parse HEAD
python -B docs/reviews/2026-12-13/check_results.py
python -B docs/reproducibility/check_delivery.py
```

两条 Python 命令只读取本地文件，均无需安装项目依赖、PDK 或 ngspice。
记录提交号和两个退出码。退出码为 0 时，按下表核对范围。

| 检查 | 本快照的预期结果 |
| --- | --- |
| 历史结果文件 | Task 6、8、9 分别 95、147、206 个，`sha256_mismatches` 均为空 |
| Task 6 共同截断点 | 92 次 AC 下，Full 和 Screened 的 RMST 分别为 76.10 和 34.74 |
| Task 9 | smoke、等候选、等模拟时间分别为 240、1,600、4,386 条评估，共 184 个实验单元。等时间两组均为 0/40 成功 |
| 交付清单 | 两份登记的压缩及解压哈希通过。仅检出仓库时验证 1,372 项，另有 369,994 项需要外部数据 |

检查器合并 [保护清单](../../research/sky130/two_stage_ota/task9_9/final_freeze_preparation/protected_inventory.json)、
[历史来源登记](../../research/sky130/two_stage_ota/task9_9/final_freeze_preparation/historical_registry_coverage.json.gz)
和 [恢复清单](../../research/sky130/two_stage_ota/task9_9/recovery_preflight_20261028/closeout.json)，
按相对路径去重后共 371,366 项。这个计数涵盖指定清单中的路径，不能用作独立样本量。
可从 [架构复盘](../reviews/2026-12-13/README.md) 查阅统计口径和局限。该复盘记录的是加入检出规则之前的状态。

## 2. 需要全部原始运行记录时

通过受控渠道从原实验机取得 `research_runs/device_handoff_20261220/` 中的 ZIP。
在新设备上将它们放入同一目录，例如仓库根目录下的 `research_runs/device_handoff_20261220/`。
无需解压。文件名、大小、来源和 SHA-256 在 [manifests](manifests/) 中。

| 归档 | 用途 |
| --- | --- |
| `task6_raw_evidence.zip`、`task7_raw_evidence.zip`、`task8_raw_evidence.zip`、`task9_raw_evidence.zip` | 对应原始运行和仿真记录 |
| `task9_5_raw_evidence.zip`、`task9_5_full_raw_evidence.zip` | 可行性及完整表征记录 |
| `supporting_runs.zip` | 早期 seed、成本分析、Task 7 校准与探测、Task 9.6 和 9.7 补充记录 |
| `excluded_task9_history.zip` | 已判无效的历史运行，仅用于排除登记追溯，严禁并入正式结果 |

```console
python -B docs/reproducibility/check_delivery.py --archives research_runs/device_handoff_20261220 --supplement research_runs/device_handoff_20261220
```

完整交付应显示 `Checked 371366/371366 distinct paths. Outside selected scope: 0.`。
仅有前六包时可省略 `--supplement` 和其路径，预期验证 337,307 项。工具会验证 ZIP 整包哈希，
再读取指定清单覆盖的成员核对大小和哈希，不向工作区写入归档内容。如需查看原始日志，
在独立目录解压并保留相对路径，避免覆盖已有研究文件。

## 3. 重新运行仿真

复算历史结果和在新设备上启动仿真有不同的环境要求。一般开发环境见
[安装说明](../../README.md#环境与安装)。原研究环境采用 Windows x64、Python 3.12、
[锁定依赖](../../requirements-research.lock)、[ngspice 46](../../tools/README.md)
和 SKY130A。完整工具安装、虚拟环境、临时缓存、私钥与保管材料不在交付范围。

Task 9.9 最终定义为 `b7216a25eaeee3a3f9c31cc3766668889b0719b123a84dae73a1bc1e3d83b29e`，
状态为待独立验证。历史冻结核验还绑定 Windows 构建 26100、绝对路径、依赖与模型字节。
2026-12-13 的复盘在构建 26300 上记录了环境差异。10 月恢复记录只证明当时的状态。
独立设备应先按 [部署检查](../../research/sky130/two_stage_ota/task9_9/recovery_preflight_20261028/DEPLOYMENT_CHECKLIST.md)
进行只读核对。以上检查不启动任何正式流程，也不解除 Task 10 的门禁。
