# OIPD V4.6 数据说明

## 数据源

V4.6 支持 daily 与 4h 双频研究口径。生产样例采用 `daily, window=5`。

| 频率 | 默认路径 | 用途 |
|---|---|---|
| daily | `data/pandaai_future_daily/{SYMBOL}_daily.parquet` | `OIPD_daily_5`, close -> next_close |
| 4h | `data/pandaai_bars_4h/bars_4h_YYYY.parquet` | 研究口径 `OIPD_4h_2`, close -> next_open |

脚本也可以直接传入外部文件:

```bash
python3 scripts/factor.py --freq daily --windows 5 --input-parquet daily_bars.parquet
python3 scripts/factor.py --freq 4h --windows 2 --input-parquet bars_4h.parquet
```

## 必需字段

| 字段 | 类型 | 说明 |
|---|---|---|
| date | datetime/date/string | bar 时间 |
| symbol | string | 品种代码 |
| open | float | 开盘价 |
| high | float | 最高价 |
| low | float | 最低价 |
| close | float | 收盘价 |
| volume | float | 成交量 |
| open_interest | float | 持仓量 |
| roll_flag | bool | 可选，换月标记 |

兼容别名:

| 原字段 | 标准字段 |
|---|---|
| trade_date / datetime / time | date |
| ts_code / code / underlying_symbol | symbol |
| oi / openinterest / open_int | open_interest |
| vol | volume |

## forward return 口径

- daily: `next_close / close - 1`
- 4h: `next_open / close - 1`
- 禁止在验证或回测里使用未来 bar 的价格、OI 或截面信息构造当前因子。

4h 口径注意: 如果 `open_interest` 来自 daily OI 并按交易日合并到每根 4h bar，同一交易日内多根 4h bar 的 OI 相同，4h 因子中的 OI 变化代表日频持仓变化，不代表真实日内持仓变化。

## 因子字段

`scripts/factor.py` 输出:

| 字段 | 说明 |
|---|---|
| date | 因子形成时间 |
| symbol | 品种代码 |
| freq | `daily` 或 `4h` |
| window | 计算窗口 |
| factor_id | 如 `OIPD_daily_5` |
| factor_name | 如 `OI背离V4.6-daily-5` |
| factor_value | ensemble 原始因子值 |
| raw_signal | 未压缩的连续信号 |
| signal | [-1, 1] 主信号 |
| score | 0-100 标准化评分 |
| rank | 同日期截面排名 |
| confidence | [0, 1] 置信度 |
| data_version | `4.6` |
| signal_oi_accel | OI 二阶导信号 |
| signal_vol_gated | 波动率门控信号 |
| signal_cs | 截面 OIPD 信号 |

## 生产数据库

`scripts/build_parquet.py` 输出 `数据库.parquet`，15 列 schema:

`trade_date/asset_type/symbol/factor_id/factor_name/factor_value/score/rank/signal/confidence/data_version/signal_oi_accel/signal_vol_gated/signal_cs/update_time`

生产样例:

- factor_id: `OIPD_daily_5`
- factor_name: `OI背离V4.6-daily-5`
- data_version: `4.6`
- 行数: 69,267
- 品种: 79
- 日期: 2020-02-20 到 2026-06-18

## 数据质量检查

- `open_interest` 必须非空，并按 `symbol/date` 与价格对齐。
- 同一品种内按 `date` 排序后计算滚动变化和 forward return。
- daily 与 4h 不要混在同一次 `--freq` 计算中。
- 重新构建生产 parquet 前，先运行 `validate.py` 检查 point-in-time 截断一致性。
