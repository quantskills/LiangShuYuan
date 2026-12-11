---
name: skill-strategy-gate-production
description: 当需要读取策略放行协议判定结果（放行/拒绝/证据不足）时，使用此 skill。该 skill 只读取已生成的 Parquet 结果，不重复判定。
tags: [quant, build, production, strategy, gate, deployment]
---

# 策略放行协议生产结果

## 工具定位
- 工具类型：评估型 BUILD
- 服务对象：agent / Alpha / 人工复盘
- 是否可被 Alpha 调用：是

## 结果文件
- 文件路径：`数据库.parquet`
- 数据格式：Parquet
- 更新频率：策略指标变化时由 `开发产物/scripts/build.py` 重跑
- 生成任务：`python 开发产物/scripts/build.py`

## 主键
```text
trade_date + build_id + target_id + case_type
```

## 字段说明

| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | string | 结果生成日期 |
| build_id | string | 固定 `SGT` |
| build_name | string | 固定 `strategy-gate` |
| target_id | string | 策略名（主键） |
| case_type | string | 案例类型 defect/normal/fixed/custom |
| verdict | string | 判定 pass/reject/insufficient |
| n_rejects | int | 命中硬伤数 |
| hit_rules | string | 命中的规则名（顿号分隔） |
| evidence | string | 证据（具体数字定位） |
| result_json | string | 6 检测器逐条结果 JSON |
| data_version | string | `strategy-gate-v1` |
| update_time | string | 结果生成时间 |

## 读取规则

```python
import pandas as pd

df = pd.read_parquet("数据库.parquet")

# 被拒绝（有硬伤）的策略
rejected = df[df["verdict"].eq("reject")]

# 放行的策略
passed = df[df["verdict"].eq("pass")]

# 证据不足的策略
insufficient = df[df["verdict"].eq("insufficient")]
```

## 禁止行为
- 不允许在生产读取环节重复判定
- 不允许手工修改 `数据库.parquet`
- 生产结果异常时必须提示数据日期与异常原因
