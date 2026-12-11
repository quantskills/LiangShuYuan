---
name: alpha-f11-seat-ensemble
description: "Seat concentration + incremental position-change ensemble alpha factor for futures. Computes F11_SEAT_ENSEMBLE_20d using V3 reversal (concentration level) + INC momentum (net position change rate) with dynamic concentration-driven weighting, fully inlined F13 sub-signal logic, and no external factor dependency."
repository: quantskills/alpha-f11-seat-ensemble
tags: [seat-concentration, futures, position-ranking, ensemble, alpha-factor, microstructure, china-futures]
requires: [numpy, pandas, pyarrow]
summary_zh: 席位集中度+增量动态ensemble alpha因子：V3反转(集中度水平) + INC动量(净持仓变化率)，集中度驱动动态加权，52品种IC+0.022/Sharpe+0.339
summary_en: "Seat concentration + incremental position-change dynamic ensemble alpha factor for Chinese futures: V3 reversal + INC momentum with concentration-driven weighting, 52 symbols, IC +0.022, Sharpe +0.339"
quantSkills:
  organization: https://github.com/quantskills
  repository: quantskills/alpha-f11-seat-ensemble
  repository_url: https://github.com/quantskills/alpha-f11-seat-ensemble
  project_type: skill
  collection: factor
  license: GPL-3.0
  category: factor
  tags: [seat-concentration, futures, position-ranking, ensemble, alpha-factor, microstructure, china-futures]
  platforms: [claude-code, codex]
  language: zh-en
  status: stable
  validation_level: runnable
  maintainer_type: community
  requires: [numpy, pandas, pyarrow]
  summary_zh: 席位集中度+增量动态ensemble alpha因子：V3反转(集中度水平) + INC动量(净持仓变化率)，集中度驱动动态加权，52品种IC+0.022/Sharpe+0.339
  summary_en: "Seat concentration + incremental position-change dynamic ensemble alpha factor for Chinese futures: V3 reversal + INC momentum with concentration-driven weighting, 52 symbols, IC +0.022, Sharpe +0.339"
---

# F11 席位集中度+增量 Ensemble 因子

## 因子逻辑

- factor_id: `F11_SEAT_ENSEMBLE_20d`
- factor_name: `席位集中度+增量ensemble-20d`
- asset_type: `future`
- 频率与窗口: daily, 20 天观察窗口
- 核心假设: 席位集中度水平过高后存在反转压力，净持仓增量若持续同向则提供动量确认
- 因子公式: `ENS_DYNAMIC_CONC = conc_weight × (-V3_raw) + inc_weight × INC_raw`
- 动态权重: 由 `control_quality` 和 `dominant_cr5` 驱动
- 审计状态: 已通过第三方审计，60/100 问题状态已全部修复；F13 子信号已完整内联，无外部依赖

该因子是品种内时序因子，不做横截面排序。

## 输入数据

需传入期货席位持仓排名数据，格式如下：

| 字段 | 类型 | 说明 |
|---|---|---|
| symbol | str | 期货品种代码 |
| trade_date | str/datetime | 交易日期 |
| broker | str | 席位/会员名称 |
| rank | int | 排名 |
| long_position | float | 多头持仓 |
| long_change | float | 多头持仓变化 |
| short_position | float | 空头持仓 |
| short_change | float | 空头持仓变化 |

数据来源: PandAI/PandaAI `get_future_netposi_rank()`，或交易所公布的会员持仓排名。

## 使用方式

```bash
# 直接传入席位排名数据
python3 scripts/factor.py --input-posi-file /path/to/position_data.parquet

# 指定品种和日期
python3 scripts/factor.py --input-posi-file data.parquet --symbols I,RB,MA --start-date 2024-01-01 --end-date 2026-06-22

# 完整流程
python3 scripts/factor.py --input-posi-file posi.parquet
python3 scripts/validate.py --input-parquet factor_f11_seat_ensemble_20d.parquet
python3 scripts/backtest.py --input-parquet factor_f11_seat_ensemble_20d.parquet
python3 scripts/build_parquet.py --input-parquet factor_f11_seat_ensemble_20d.parquet
```

## 输出

- 开发因子: `factor_f11_seat_ensemble_20d.parquet`
- 生产数据库: `数据库.parquet` (15列标准schema)

| 列名 | 说明 |
|------|------|
| trade_date | 交易日期 |
| symbol | 品种代码 |
| factor_id | F11_SEAT_ENSEMBLE_20d |
| factor_value | 原始因子值 |
| score | 0-100评分 |
| signal | [-1,1] 方向信号 |
| confidence | [0,1] 置信度 |

## 回测摘要

| 指标 | 值 |
|---|---:|
| 样本区间 | 2024-06-03 到 2026-06-17 |
| 品种数 | 52 |
| IC | 0.022 |
| RankIC | 0.018 |
| Sharpe | 0.339 |
| WinRate | 48.3% |
| 正IC品种占比 | 55.8% |

*回测口径: T close → T+20 close, 品种内时序IC, 等权诊断组合, 未扣费*

## 限制

- 品种内时序信号，不做横截面排序
- `signal_oi_accel`/`signal_vol_gated`/`signal_cs` 保留为 NaN
- 需传入完整的席位排名数据，不内置数据拉取逻辑

## Agent 执行规则

1. `factor.py` — 确认输出非空、品种数与日期范围正确
2. `validate.py` — 字段完整性、时序正确、无未来函数
3. `backtest.py` — IC/ICIR/Sharpe/WinRate/分层收益
4. `build_parquet.py` — 生成生产 15 列 parquet
