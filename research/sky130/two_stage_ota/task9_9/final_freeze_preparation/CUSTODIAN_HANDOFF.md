# 用户保管操作说明（未执行）

保管者已确认：用户本人；隔离环境：独立设备；加密：age 公钥加密，私钥仅留在该设备。
这项选择不是“设备已配置好”或“holdout 已封存”的证据。当前正式 calibration/holdout 均为 0。

## 先完成设备准备，暂不生成

1. 在执行代理无法访问的独立设备准备用户私有目录，例如 `C:\CircuitPilotPrivate\task9_9`。
   不开启代理访问、共享输出目录或将私有目录映射回本仓库。
2. 将本次本地提交的非敏感代码、冻结记录、排除登记、计划及环境清单交付该设备。
   采样仍调用原 `task9_9_calibration_sampling.generate_partition`，不可换实现或版本。
   精确版本来自 `freeze_candidate_successor/environment_identity.json`：Python 3.12.7（原 Anaconda 构建）、
   SciPy 1.18.0；NumPy 版本及包文件哈希以该清单为准。准备入口会调用原文件身份检查，
   包括冻结代码、模型、可执行文件和运行环境的字节身份，但不启动可执行文件。
   独立设备如果无法满足此检查，应报告具体差异；不要更新基准或环境哈希后自行生成。
3. 用户在该设备准备 age 和私钥；私钥、公钥文件、口令均不交给代理、不写仓库。
   保留受控备份并确认以后能解密，但不要向代理展示任何密钥材料。
4. 只向本聊天确认设备/工具准备状态。届时按本次已有的条件授权，在**新记录**中落实实际
   readiness 与单一输出路径；保留所有 `*_template.json` 不变。无需重复批准最终定义。

## 条件满足后的固定操作顺序

先生成 8 个 calibration（seed 9909001，Sobol d=12、scramble=true、m=3），保存并提交分区及参数承诺。
然后才在独立设备生成 4 个 holdout（seed 9909002，m=2）；排除历史、批内及 calibration 近邻，
冻结 unit-space L∞ <= 0.02。任何异常/重复/派生近邻均停止整批，保留生成尝试和失败记录，
不得改 seed、改路径逃避已失败的生成尝试、补点或重抽。

新准备包装器的默认命令只显示状态，**不会生成**：

```powershell
.venv/Scripts/python.exe -B scripts/task9_9_partition_preparation.py --partition sealed_holdout
```

只有设备准备和冻结/登记绑定满足时，使用新建实际请求（不是原模板），调用：

```powershell
.venv/Scripts/python.exe -B scripts/task9_9_partition_preparation.py --partition fresh_calibration --request CALIBRATION_REQUEST --output CALIBRATION_FILE --generate
```

完成并提交 calibration 后，由用户在独立设备调用：

```powershell
.venv/Scripts/python.exe -B scripts/task9_9_partition_preparation.py --partition sealed_holdout --request PRIVATE_HOLDOUT_REQUEST --calibration CALIBRATION_FILE --output C:/CircuitPilotPrivate/task9_9/sealed_holdout.json --generate
```

包装器拒绝在原执行设备生成 holdout、拒绝把明文输出到仓库；检查实际请求绑定和冻结环境。
设备标记与用户隔离声明是流程保护，不是已完成的第三方设备隔离审计。
包装器只输出计数/哈希，不展示参数；其 `generated_not_measured_not_sealed` 状态不代表封存。

在独立设备加密（以下只有占位路径，无密钥值；当前未运行）：

`age-keygen` 仅用于**首次**准备且目标私钥文件不存在时；步骤 3 已准备私钥的用户不要再执行它。
不得为了新一批样本覆盖已有私钥。以下是准备与加密的命令清单，不是要求加密前重建密钥。

```powershell
age-keygen -o C:/CircuitPilotPrivate/task9_9/private.key
age -R C:/CircuitPilotPrivate/task9_9/recipients.txt -o C:/CircuitPilotPrivate/task9_9/sealed_holdout.age C:/CircuitPilotPrivate/task9_9/sealed_holdout.json
```

用户将生成的公钥写入私有 `recipients.txt`；先检查目标密文不存在，防止 age 覆盖已有输出。
上述参数和覆盖行为依据 [age 官方使用说明](https://github.com/FiloSottile/age#usage)。
**这些密钥/参数文件仅在用户独立设备存在，不提交本仓库、不通过聊天发送。**

仅回传：`sealed_holdout.age`、不含参数的 `sealed_holdout.json.commitments.json`，以及用户封存确认：
冻结记录/登记/生成工具身份、calibration 分区哈希、holdout 明文承诺、密文 SHA-256、样本承诺、
实际生成与封存时间、私钥由用户保管且代理未访问明文的确认。
生成尝试记录的非敏感版本也归档。任何意外参数曝光，应记录并停止，不能重新封存后称同一批仍独立。
封存必须早于任何 calibration 测量结果。密文和确认核验后才能完成执行前 item hashes/审批记录。

不得运行仿真或解封 holdout；真实执行和 holdout 开启均需后续单独批准。
