---
name: skill-disclosure-calendar-production
description: 读取披露日历与预告一致性生产结果（v2，含 plan_deviation 口径）。
tags: [quant, build, production, disclosure]
---

# 生产结果 · disclosure-calendar-v2

## 文件

| 文件 | 说明 |
|---|---|
| `数据库.parquet` | 8090 行 / 5163 只，主键 `(trade_date, build_id, target_id, result_type)` |
| `sample_dashboard.html` | 暗色看板：披露状态、一致性、需关注 / 经营计划观察分表 |

## 关键枚举

- `disclosure_status`: on_time / delayed / rescheduled / unknown
- `consistency_status`: within_range / outside_range / **plan_within / plan_deviation** / forecast_only / ...
- `result_value`: normal / watch / attention
- `data_version`: **disclosure-calendar-v2**

## 读取示例

```python
import pandas as pd
df = pd.read_parquet("生产产物/数据库.parquet")
plan_watch = df[(df["consistency_status"] == "plan_deviation") & (df["result_value"] == "watch")]
attention = df[df["result_value"] == "attention"]
```

## 修正说明

v1 → v2：`forecast_type` 含「经营计划」的 outside_range 已改为 plan_deviation；古井贡酒 000596.SZ 从 attention 降为 watch。
