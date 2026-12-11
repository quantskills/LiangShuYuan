---
name: skill-strategy-scoring-production
description: 当需要读取策略打分结果（0-100 分 + A/B/C/D 评级）时，使用此 skill。该 skill 只读取已生成的 Parquet 结果，不重复打分。
tags: [quant, build, production, strategy, scoring]
---

# 策略打分生产结果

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
trade_date + build_id + target_id + result_type
```

## 字段说明

| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | string | 结果生成日期 |
| build_id | string | 固定 `SSS` |
| build_name | string | 固定 `strategy-scoring` |
| target_id | string | 策略名（主键） |
| result_type | string | 固定 `strategy_score` |
| result_value | float | 综合分 0-100 |
| rating | string | A/B/C/D |
| ann_return | float | 年化收益 |
| max_drawdown | float | 最大回撤（负值） |
| sharpe | float | 夏普比率 |
| win_rate | float | 胜率 |
| t_stat | float | 收益 t 值 |
| p_value | float | 收益 p 值 |
| n_samples | int | 样本量 |
| result_json | string | 六维得分 + 结论 + 诊断 JSON |
| data_version | string | `strategy-scoring-v1` |
| update_time | string | 结果生成时间 |

## 读取规则

```python
import pandas as pd

df = pd.read_parquet("数据库.parquet")

# 取最高分策略
best = df.sort_values("result_value", ascending=False).iloc[0]

# 取否决（D 级）策略
rejected = df[df["rating"].eq("D")]

# 展开某策略六维得分
import json
dims = json.loads(best["result_json"])["dimensions"]
```

## 禁止行为
- 不允许在生产读取环节重复打分
- 不允许手工修改 `数据库.parquet`
- 生产结果异常时必须提示数据日期与异常原因
