---
name: alpha-a2-production
description: 当需要读取首板低开低吸因子（A2）的生产计算结果时，使用此 skill。只读取已生成的 Parquet 结果，不在调用时重新计算因子。
tags: [quant, alpha, production, stock]
---

# 首板低开低吸生产结果（A2）

## 适用场景
- 当用户需要查询首板低开低吸因子最新结果时
- 当交易 agent 需要使用该因子辅助交易判断时

## 结果文件
- **文件路径**：`./alpha-a2-production/database.parquet`
- **数据格式**：Parquet
- **更新频率**：每日开盘后更新（T-1 日首板，T 日开盘确认低开幅度后写入）
- **生成方式**：由 `alpha-a2` 开发 skill 中的 `factor.py` 定时运行生成

## 主键
- `trade_date`（信号确认日，即 T 日）
- `ts_code`
- `factor_id`（固定为 `"A2"`）

## 字段说明

| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | string | 信号确认日（T 日，即低开日），格式 YYYYMMDD |
| as_of_date | string | 因子值确认日（与 trade_date 一致，即 T 日），格式 YYYYMMDD |
| asset_type | string | 固定为 `stock` |
| ts_code | string | 股票代码，如 `000001.SZ` |
| factor_id | string | 固定为 `A2` |
| factor_name | string | 固定为 `首板低开低吸` |
| factor_value | float | T 日低开幅度，取值范围 [-0.04, -0.03]（T-1 日首板后，T 日开盘确认）|
| rank | float | 横截面排名，同日内 1 为最高（越接近 -3.5% 排名越高），hold 信号为 NaN |
| score | float | 横截面百分位评分 0-100，越接近 -3.5% 得分越高 |
| signal | string | `buy`（满足低吸条件）/ `hold` |
| data_version | string | 数据版本，格式 `v{YYYYMMDD}` |
| update_time | string | 结果生成时间，格式 `YYYY-MM-DD HH:MM:SS` |

## 读取规则

```python
import pandas as pd

df = pd.read_parquet("./alpha-a2-production/database.parquet")

# 查询最新交易日的 buy 信号
latest_date = df["trade_date"].max()
signals = df[(df["trade_date"] == latest_date) & (df["signal"] == "buy")]
signals = signals.sort_values("score", ascending=False)
print(signals[["ts_code", "factor_value", "score"]])
```

交易 agent 读取时：
1. 优先使用最新有效交易日（`trade_date` 最大值）的结果
2. 若最新结果不存在，可回退最近有效交易日，但须说明数据日期
3. 筛选 `signal == "buy"` 的标的，按 `score` 降序排列优先处理

## 禁止行为
- 不允许在 agent 调用时重新拉取原始行情
- 不允许在 agent 调用时重新计算因子
- 不允许手工修改 Parquet 结果
