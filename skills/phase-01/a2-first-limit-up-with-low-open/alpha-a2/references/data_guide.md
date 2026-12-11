# 数据说明（首板低开低吸因子）

## 数据源

所有数据通过 `panda_data` 库获取，禁止使用本地临时文件。

```python
import panda_data
```

## 核心接口

### get_stock_daily — A 股日线数据

```python
df = panda_data.get_stock_daily(
    start_date="20180101",
    end_date="20241231",
    fields=["date", "symbol", "open", "close", "high", "low",
            "pre_close", "limit_up", "limit_down", "trade_status",
            "volume", "amount", "name"]
)
```

| 字段 | 类型 | 说明 | 本因子用途 |
|---|---|---|---|
| date | string | YYYYMMDD | 日期索引 |
| symbol | string | 股票代码，如 000001.SZ | 标的识别 |
| open | float | 开盘价（不复权） | T+1 买入价 |
| close | float | 收盘价（不复权） | 首板判断 |
| pre_close | float | 前收盘价 | T+1 低开幅度计算 |
| limit_up | float | 当日涨停价 | 首板判断 close ≈ limit_up |
| trade_status | int | 停牌标志，0=正常 | 过滤停牌 |
| volume | float | 成交量 | 辅助过滤零成交 |
| name | string | 股票名称 | 过滤 ST（名称含"ST"） |

### get_trade_cal — 交易日历

```python
cal = panda_data.get_trade_cal(
    start_date="20180101",
    end_date="20241231",
    exchange="SH",
    is_trading_day=1
)
# 返回字段：nature_date, pretrade_date, next_trade_date
```

用于：
- 确定 T+1、T+2 对应的具体交易日
- 避免因节假日造成日期偏移错误

### get_prev_trade_date — 前 N 个交易日

```python
prev = panda_data.get_prev_trade_date(date="20240101", n=20)
# 返回字段：date（前第20个交易日）
```

用于：首板窗口期的开始日期计算。

### get_trade_list — 当日在售股票列表

```python
stocks = panda_data.get_trade_list(date="20240101")
# 返回字段：symbol, date
```

用于：获取每日全量股票池，与日线数据做联合过滤。

## 数据口径说明

| 事项 | 口径 |
|---|---|
| 复权 | 不复权（原始价格），首板判断和短期收益计算均用原始价格 |
| 交易日历 | 上交所（SH）为准 |
| 首板窗口 | 往前推 20 个自然交易日 |
| 涨停价比较 | `abs(close - limit_up) < 0.01`，规避浮点误差 |
| ST 过滤 | `name` 字段包含 "ST" 或 "*ST" |
| 停牌过滤 | `trade_status == 0` 为正常交易，否则排除 |
| 新股过滤 | 要求连续上市交易日 ≥ 20 个交易日 |
| 科创板过滤 | `symbol` 不以 "688" 开头（涨跌停幅度 20% 不同）|
| 北交所过滤 | `symbol` 不以 "8" 或 "4" 开头 |

## 字段计算公式

- **低开幅度**：`(open_T - pre_close_T) / pre_close_T`（T 日低开幅度）
- **单笔收益**：`(open_T2 - open_T1) / open_T1 - 0.0016`（扣除手续费：买入佣金 0.03% + 卖出佣金 0.03% + 印花税 0.1% = 合计 0.16%）
- **rank 横截面排名**：按 factor_value 降序排名（越接近 -3.5% 排名越靠前），同日内 1 为最高
- **score 横截面归一化**：`(rank - 1) / (n - 1) * 100`，其中 n 为同日首板信号数，越接近 -3.5% 得分越高

## 输出字段说明

| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | string | 信号确认日（T 日，即低开日），格式 YYYYMMDD |
| as_of_date | string | 因子值确认日（与 trade_date 一致，即 T 日），格式 YYYYMMDD |
| factor_value | float | T 日低开幅度，取值范围 [-0.04, -0.03] |
| rank | float | 横截面排名，同日内 1 为最高（buy 信号），hold 信号为 NaN |
| score | float | 横截面百分位评分 0-100，越接近 -3.5% 得分越高 |
| signal | string | buy（满足条件）/ hold（不满足） |
