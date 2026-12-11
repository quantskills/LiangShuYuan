---
name: lynch-peg-hunter-production
description: 当需要读取 Peter Lynch PEG 成长股 Hunter 的生产结果或轻量审计样本时，使用此 skill。该 skill 只读取已生成的 Parquet 结果，不在查询时重新拉取 PandaAI data 或重新计算评分。
---

# Peter Lynch PEG 成长股 Hunter 生产结果

## 工具定位

- 工具类型：监控预警型 / 评估体系型 BUILD 生产读取层
- 服务对象：agent / Alpha / 人工复盘
- 是否可被 Alpha 调用：是

## 结果文件

- 主结果：`lynch_peg_signals.parquet`
- BUILD 标准结果：`lynch_peg_build_results.parquet`
- 数据格式：Parquet
- 更新频率：交易日收盘后或财报/市值数据刷新后
- 生成任务：开发 skill 的 `scripts/export_production.py`

本目录中的 parquet 可以由离线样本生成，用于字段契约审计；实盘生产应使用 PandaAI data live 模式重新生成。

## 主键

- `trade_date`
- `build_id`
- `target_id`
- `result_type`

## 字段说明

`lynch_peg_build_results.parquet`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `trade_date` | string | 结果所属日期。 |
| `build_id` | string | 固定为 `lynch-peg-hunter`。 |
| `build_name` | string | BUILD 名称。 |
| `target_id` | string | 股票代码。 |
| `result_type` | string | 固定为 `signal`。 |
| `result_value` | string | `buy` / `watch` / `avoid`。 |
| `result_json` | string | 完整单票评分结果 JSON。 |
| `source_data_date` | string | 原始市场财务数据日期或财报日期。 |
| `data_version` | string | 数据版本。 |
| `update_time` | string | 生成时间。 |

`lynch_peg_signals.parquet` 是宽表，包含 PEG、PE、增长率、现金流质量、分析师一致性、评分、信号和阻断原因。

## 读取规则

```python
import pandas as pd
from pathlib import Path

root = Path("skill-lynch-peg-hunter/production")
df = pd.read_parquet(root / "lynch_peg_build_results.parquet")
latest = df["trade_date"].max()
signals = df[(df["trade_date"] == latest) & (df["result_value"] == "buy")]
```

## 禁止行为

- 不允许在 agent 查询生产结果时重新触发 PandaAI data 拉取。
- 不允许手工修改 Parquet 结果。
- 不允许忽略 `block_reason`、`risk_level` 和 `data_quality_score` 直接交易。
- 不允许把 `watch` 当成买入信号。
- 生产结果异常时必须提示数据日期和异常原因。
