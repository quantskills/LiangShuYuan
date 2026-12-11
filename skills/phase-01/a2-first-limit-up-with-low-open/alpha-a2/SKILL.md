---
name: alpha-a2
description: 当需要开发、计算、验证首板低开低吸因子时，使用此 skill。支持数据获取、因子计算、沙漏检测、回测评估和信号输出。
tags: [quant, alpha, development, stock]
---

# 首板低开低吸 Alpha（A2）

## 适用场景
- 当用户需要计算首板低开低吸因子时
- 当用户需要验证该因子是否有效时
- 当用户需要生成候选交易信号时

## 因子逻辑

- **核心假设**：首次涨停的股票（市场关注度骤升），次日低开 3-4% 时处于超卖状态，当日反弹概率较高，可在开盘时低吸，次日开盘获利了结。
- **T-1 日**：首板确认 — 收盘价 ≈ 涨停价（`abs(close - limit_up) < 0.01`），且过去 20 个交易日内无涨停记录；排除 ST 股、停牌股、上市不足 20 日新股。
- **信号日 T（trade_date）**：低开日 — 开盘价相对前收盘低开幅度满足 `-4% ≤ (open - pre_close) / pre_close ≤ -3%`，以开盘价买入。
- **T+1 日**：卖出日 — 次日开盘价卖出。
- **因子值**：T 日低开幅度（负值，越接近 -3.5% 得分越高）。
- **排序方向**：分数越高，信号质量越好。
- **适用市场**：A 股沪深两市（不含科创板、北交所）。

## 输入数据

因子计算使用 `panda_data` 数据拉取库。

| 字段 | 说明 | 来源 |
|---|---|---|
| trade_date | 交易日期 | get_stock_daily |
| ts_code | 股票代码 | get_stock_daily |
| open | 开盘价（不复权） | get_stock_daily |
| close | 收盘价（不复权） | get_stock_daily |
| pre_close | 前收盘价 | get_stock_daily |
| limit_up | 当日涨停价 | get_stock_daily |
| trade_status | 停牌标志（0=正常） | get_stock_daily |

## 输出结果

| 字段 | 说明 |
|---|---|
| trade_date | T 日（低开日），格式 YYYYMMDD |
| as_of_date | T 日（与 trade_date 一致），格式 YYYYMMDD |
| factor_value | T 日低开幅度，取值 [-0.04, -0.03] |
| rank | 横截面排名，同日内 1 为最高（越接近 -3.5% 排名越高） |
| score | 横截面百分位评分 0-100，越接近 -3.5% 得分越高 |
| signal | buy（满足条件）/ hold（不满足） |

## 使用方式

```bash
# 计算因子（默认计算最近 1 年）
python scripts/factor.py

# 指定日期范围
python scripts/factor.py --start_date 20200101 --end_date 20241231

# 验证（三层沙漏）
python scripts/validate.py

# 回测评估
python scripts/backtest.py
```

## 验收要求
- 不允许未来函数（T+1/T+2 数据仅用于回测收益计算，不用于 T 日信号生成）
- 必须有样本外验证（训练 2018-2021，测试 2022-2024）
- 必须有回测指标（IC/ICIR/分层收益/最大回撤/换手率）
- 必须使用 panda_data 数据拉取库
- 不通过验证不得进入生产

## 已知局限
- 日线数据无法判断涨停封板质量（全天封板 vs 尾盘封板），本版本不做区分
- 买入价使用开盘价（T+1），存在滑点，实盘需酌情调整
