---
name: alpha-f4-oipd
description: "OI-Price Divergence (OIPD) factor V4.6 for futures. Computes open interest vs price divergence signals with a multi-signal ensemble (S1-S4) enhanced by OI acceleration, volatility gating, divergence-sign handling, OI up/down weighting, and normalized weights for integration into multi-factor workflows."
repository: quantskills/alpha-f4-oipd
tags: [oi-divergence, open-interest, futures, price-discrepancy, multi-signal, ensemble, volatility-gating, china-futures]
requires: [numpy, pandas, pyarrow]
summary_zh: OI价格背离因子V4.6(OIPD)：4路OI-Price背离信号ensemble(S1-S4)+OI加速度+波动率门控+截面增强，79品种，Ensemble IC +0.0165(p=0.005)，最强单信号signal_cs IC +0.0522
summary_en: "OI-Price Divergence factor V4.6 (OIPD): 4-signal ensemble (S1-S4) with OI acceleration + volatility gating + cross-sectional enhancement, 79 symbols, Ensemble IC +0.0165 (p=0.005), strongest signal_cs IC +0.0522"
quantSkills:
  organization: https://github.com/quantskills
  repository: quantskills/alpha-f4-oipd
  repository_url: https://github.com/quantskills/alpha-f4-oipd
  project_type: skill
  collection: factor
  license: GPL-3.0
  category: factor
  tags: [oi-divergence, open-interest, futures, price-discrepancy, multi-signal, ensemble, volatility-gating, china-futures]
  platforms: [claude-code, codex]
  language: zh-en
  status: stable
  validation_level: runnable
  maintainer_type: community
  requires: [numpy, pandas, pyarrow]
  summary_zh: OI价格背离因子V4.6(OIPD)：4路OI-Price背离信号ensemble(S1-S4)+OI加速度+波动率门控+截面增强，79品种，Ensemble IC +0.0165(p=0.005)，最强单信号signal_cs IC +0.0522
  summary_en: "OI-Price Divergence factor V4.6 (OIPD): 4-signal ensemble (S1-S4) with OI acceleration + volatility gating + cross-sectional enhancement, 79 symbols, Ensemble IC +0.0165 (p=0.005), strongest signal_cs IC +0.0522"
---

# OIPD OI价格背离因子 V4.6

## 因子逻辑

- factor_id: `OIPD_daily_5`
- factor_name: `OI背离V4.6-daily-5`
- asset_type: `future`
- 频率与窗口: daily, 5 天观察窗口；脚本也保留 `4h` / window=2 研究口径
- 覆盖: 79 品种，2020-02 到 2026-06，daily + 4h 双频研究数据
- 核心假设: 价格方向与持仓量变化背离时，短期价格可能向持仓确认方向修正
- 审计状态: V4.6 已通过第三方审计，72/100 问题状态已全部修复；核心逻辑已强化，包括背离符号入信号、OI 涨降权和权重归一化

方向规则:

- 价格涨 + OI 降: 多头撤退，偏空
- 价格跌 + OI 降: 空头撤退，偏多

V4.6 将 OI-Price 背离拆成 4 路信号 ensemble:

| 组件 | 说明 |
|---|---|
| S1 时序背离 | 品种内价格变化与 OI 变化滚动标准化后的背离 |
| S2 价格动量 | OI 撤退状态下的价格动量反向确认 |
| S3 OI 动量/加速度 | OI 二阶导捕捉持仓变化的加速撤退 |
| S4 截面背离 | 同日多品种 OIPD 截面增强信号 `signal_cs` |

增强组件包括 `signal_oi_accel`、`signal_vol_gated` 和 `signal_cs`。波动率门控用于降低异常高波动下的信号暴露。

## 输入数据

脚本接受外部 OHLCV + OI 数据，字段如下：

| 字段 | 类型 | 说明 |
|---|---|---|
| date | datetime/date/string | bar 时间或交易日期 |
| symbol | str | 期货品种代码 |
| open | float | 开盘价 |
| high | float | 最高价 |
| low | float | 最低价 |
| close | float | 收盘价 |
| volume | float | 成交量 |
| open_interest | float | 持仓量 |
| roll_flag | bool | 可选，换月标记 |

若不传 `--input-parquet` 或 `--input-csv`，脚本会尝试读取 skill 根目录下的 `data/pandaai_future_daily/` 或 `data/pandaai_bars_4h/`。

## 使用方式

```bash
# 计算 daily-5 OIPD V4.6
python3 scripts/factor.py --freq daily --windows 5 --input-parquet /path/to/daily_bars.parquet --output factor_oipd_v4_6_daily.parquet

# 验证 point-in-time、样本外和 MI/IG 诊断
python3 scripts/validate.py --freq daily --windows 5 --input-parquet /path/to/daily_bars.parquet

# 回测品种内时序 IC / RankIC 和诊断组合
python3 scripts/backtest.py --freq daily --windows 5 --input-parquet /path/to/daily_bars.parquet

# 构建生产数据库 parquet
python3 scripts/build_parquet.py --input-parquet factor_oipd_v4_6_daily.parquet --output 数据库.parquet
```

已随包保留:

- `factor_oipd_v3_5_4h.parquet`: 开发因子样例，factor_id 为 `OIPD_4h_2`
- `数据库.parquet`: OIPD V4.6 生产样例

## 输出

生产数据库 `数据库.parquet` 包含 15 列:

`trade_date/asset_type/symbol/factor_id/factor_name/factor_value/score/rank/signal/confidence/data_version/signal_oi_accel/signal_vol_gated/signal_cs/update_time`

字段说明:

| 字段 | 说明 |
|---|---|
| factor_value | ensemble 原始因子值 |
| score | 0-100 标准化评分 |
| rank | 同日期截面排名 |
| signal | [-1, 1] 主方向信号 |
| confidence | [0, 1] 信号置信度 |
| signal_oi_accel | OI 二阶导增强信号 |
| signal_vol_gated | 波动率门控信号 |
| signal_cs | 截面 OIPD 背离信号 |

## 回测摘要

| 指标 | 值 |
|---|---:|
| 样本区间 | 2020-02-20 到 2026-06-18 |
| 品种数 | 79 |
| 频率 | daily, window=5 |
| Ensemble IC | +0.0165 |
| p-value | 0.005 |
| MI | 0.038 bits |
| 最强单信号 | signal_cs |
| signal_cs IC | +0.0522 |

*口径: 品种内时序 IC + 截面增强诊断；等权诊断组合未扣费/滑点/容量。*

## Agent 执行规则

1. 先运行 `scripts/factor.py`，确认因子结果非空、日期范围和品种数正确。
2. 再运行 `scripts/validate.py`，检查字段完整、point-in-time 截断一致、样本外表现和 MI/IG 诊断。
3. 然后运行 `scripts/backtest.py`，报告 IC、RankIC、分层收益、IR(SHR*)、CR、ARR、MDD、换手率和样本数。
4. 生产前运行 `scripts/build_parquet.py`，生成固定 15 列 schema 的 `数据库.parquet`。
5. 任一步失败时，报告失败命令、错误信息、输入数据日期范围和字段，不直接进入生产。

## 限制

- OIPD 是因子研究信号，不构成投资建议。
- 4h 口径若使用 daily OI 合并到日内 bar，OI 变化代表日频持仓变化，不代表真实日内持仓 tick。
- 生产样例可直接读取；重新计算需要用户提供原始 OHLCV + OI 行情。

## 依赖

- Python 3.10+
- pandas
- numpy
- pyarrow
