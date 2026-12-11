---
name: skill-a-share-dividend-arb
description: 当需要开发、刷新、验证或研究 A 股现金分红除息事件时，使用此 BUILD skill。支持 Panda data 真实数据接入、现金分红事件标准化、除息前持有与除息后修复两种模式、逐事件收益统计，以及严格动态 N_t 的日历时间研究聚合；包含无未来函数、现金单位、税费与失败即关闭校验。
tags: [quant, build, development, a-share, dividend, event-driven]
---

# A 股现金分红除息事件研究 BUILD

## 定位

- 根据股票分红构建了两类“分红套利”策略，本质为事件驱动型策略，展示两类策略的研究和回测结果，并给出未来一段时间分红事件清单。
- 依据分红事件开发的两类策略分别是`pre`--抢权策略和`post`--填权策略，值得注意的是“套利”仅为课题名称，不表示无风险、确定收益或自动交易。
- 逐事件独立回测是主结果；严格动态 \(N_t\) 日历时间聚合是辅助观察。
- 该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。
- 本目录负责构建和验证；读取已发布快照时使用 sibling production skill。

## 先读资料

- 接口、字段、日期、现金单位和价格口径：读 [references/data_guide.md](references/data_guide.md)。
- 信号时点、收益、税费、样本标签和研究聚合：读 [references/methodology.md](references/methodology.md)。

## 两种模式

| 模式 | 信号与入场 | 本次现金红利 | 默认观察终点 |
| --- | --- | --- | --- |
| `pre` | 登记日前一交易日收盘后形成信号，登记日开盘进入事件观察 | 取得 | 除息后第5个交易日开盘 |
| `post` | 除息日前一交易日收盘后形成信号，除息日开盘进入事件观察 | 不取得 | 除息后第5个交易日开盘；最短为D+1 |

不得根据结果好坏在两种模式间切换。

## 数据硬约束

只使用：

- `get_stock_cash_dividend`
- `get_stock_dividend`，仅保留纯现金分红
- `get_stock_daily`，原始、不复权行情
- `get_trade_cal`
- `get_index_daily`

必须满足：

1. 两个分红接口用于互补与对账；同一方案的现金金额只能计一次。
2. `gross_cash_per_share = div_cash_gross / round_lot`。分母缺失、非正或语义不能证明时立即失败。
3. `round_lot` 是方案现金金额对应的股数基数，不是交易所买入整手。
4. 跨除息收益使用原始价格；仅 `pre` 额外计入一次适用现金红利。
5. 信号只使用当时已公开的信息，禁止未来行情、后续实施结果或公告前数据。
6. 当前快照不能证明完整的公司行动修订版本链；报告必须保留这一 point-in-time 限制。
7. 辅助聚合只接受 `benchmark.parquet` 中 `is_trade=1` 的真实交易日历。每个事件区间的起点和下一交易日终点都必须有精确原始未复权开盘价；任一缺失立即失败，禁止用工作日历兜底或以前值填充价格。

## 标准工作流

```bash
python scripts/build.py refresh --as-of-date latest
python scripts/test.py
python scripts/validate.py --database ../skill-a-share-dividend-arb-production/database.parquet --benchmark ../skill-a-share-dividend-arb-production/benchmark.parquet --manifest ../skill-a-share-dividend-arb-production/manifest.json --metrics ../skill-a-share-dividend-arb-production/reports/metrics.json
```

成功构建原子发布：

```text
database.parquet
benchmark.parquet
manifest.json
reports/metrics.json
reports/backtest_report.md
reports/research_daily.parquet
reports/research_constituents.parquet
reports/research_aggregation.svg
```

任一接口、校验、文件回读、研究计算或哈希失败，都不得覆盖上一版 production 产物。

仅在 production 目录外生成开发诊断：

```bash
python scripts/backtest.py --database ../skill-a-share-dividend-arb-production/database.parquet --benchmark ../skill-a-share-dividend-arb-production/benchmark.parquet --output-dir ../skill-a-share-dividend-arb-research-output
```

脚本文件名为兼容入口；其输出必须遵循本文件定义的事件研究口径，不得表述为资金账户仿真。

不联网重算已验证快照：

```bash
python scripts/build.py rebacktest
```

真实接口冒烟测试：

```bash
python scripts/test.py --live-smoke
```

凭据只能来自：

```powershell
$env:PANDA_DATA_USERNAME = "你的账号"
$env:PANDA_DATA_PASSWORD = "你的密码"
```

## 主结果：逐事件独立回测

- 默认筛选门槛固定为2%：`pre_estimated_net_yield >= 0.02`，`post_estimated_gross_yield >= 0.02`。该整数门槛参考历史分布后取整；不得重新学习80分位或调整其他过滤参数。
- 每个合格事件独立进入，不受同期其他事件数量、现金或同股票其他事件影响。
- `pre` 同时报告：
  - `gross_return`：税前现金红利；
  - `tax_adjusted_before_trading_cost_return`：按适用红利税调整，但未扣交易成本；
  - `net_return`：再扣佣金、滑点和卖出印花税。
- `post` 不取得本次红利，仍分别报告毛收益、交易成本前收益和扣除真实交易成本后的净收益。
- 计划退出日不可成交时顺延到首个可成交开盘，最迟D20；仍无法退出的事件必须计数并警告，不能填零。
- 逐事件净收益继续采用真实交易成本假设，是评价事件信号的首要依据。
- 默认人读结果只展示T+5，按除息日年份及全期间分别汇总事件数、平均毛收益，以及净收益均值、中位数、样本标准差、胜率、5/25/75/95分位数、最大亏损和最大盈利。

## 辅助结果：严格动态 N_t 日历时间研究聚合

对每个模式、每个交易日研究区间起点：

```text
N_t = 当日所有活跃、合格且满足默认冻结规则的事件数
w_t = min(5%, 1 / N_t)              # N_t > 0
invested_fraction_t = N_t * w_t
cash_fraction_t = 1 - invested_fraction_t
```

执行规则：

1. 所有活跃合格默认规则事件都参与；没有槽位、先到先得、现金不足缩放或跳过。
2. 同一股票的重叠事件按不同 `event_id` 独立参与；构成表主键是 `mode × date × event_id`。
3. 每日按新的 \(N_t\) 无成本重构研究权重；不计佣金、滑点、印花税或任何重构成本。
4. 聚合只输出 `gross` 与 `tax_adjusted_before_trading_cost` 两条观察序列。
5. \(N_t=0\) 时研究敞口为0、现金权重为1、当日聚合收益为0，并保留完整交易日。
6. 不把该序列解释为真实资金可复现路径；CAGR、波动率、Sharpe、回撤等仅描述研究观察。

向用户展示时使用：

> 该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。

5% 是 `analysis_schema_version: "3.0.0"` 冻结的方法上限，不是命令行参数或用户可调阈值。修改它必须升级分析版本并重新设定未来观察起点。

## 样本治理

以下标签只保留在机器可读审计指标中，不进入默认年度统计表：

- `rule_period`：2021-01-01 至 2024-12-31，用于冻结事件筛选规则。
- `method_revision_backtest`：2025-01-01 至 2026-07-24，仅为方法修订回溯诊断，不得称为未观察样本外。
- `forward`：从2026-07-27开始；当前快照为空时允许为空，但必须明确披露。
- 修改规则、持有期、权重或聚合定义必须升级 `analysis_schema_version` 并重设未来观察起点。
- 当前分析契约固定为 `analysis_schema_version: "3.0.0"`。

## Agent 执行规则

1. 先构建事件库，再运行离线测试和 fail-closed 验证。
2. 先解释逐事件结果，再展示日历时间辅助聚合。
3. 默认分别展示 `pre`、`post` 的T+5年度及全期间宽表；分布统计统一使用净收益，平均毛收益仅作对照。
4. 详细三口径、样本标签、置信区间和退出审计计数保留在机器可读指标中，除非用户追问，不加入默认结果。
5. 所有未来价格为空，不得用模拟价格补齐。
6. 任一步失败时停止发布，说明命令、错误、数据截面与修复建议。

## 成功标准

- 事件、现金单位、日期、原始价格和来源可追溯。
- 信号、入场和退出不存在未来函数或同日偷价。
- 逐事件收益完整区分毛收益、税后交易成本前收益和真实交易成本净收益。
- 日历时间聚合包含全部活跃合格默认规则事件，权重与 \(N_t\) 恒等式逐日成立。
- `research_daily.parquet` 与 `research_constituents.parquet` 可逐日对账；SVG 只展示税后现金、交易成本前研究指数、\(N_t\) 和研究敞口 `invested_fraction`，并注明现金比例 `cash_fraction = 1 - invested_fraction`。
- 固定2%门槛、年度主表与 `analysis_schema_version: "3.0.0"` 在 manifest、指标、报告和查询结果中一致。

## 禁止事项

- 禁止使用计划外数据源、复权价重复计息或手工数据掩盖接口失败。
- 禁止从日历时间聚合推导真实成交、自动下单或可实现资金曲线。
- 禁止把历史统计、显著性或“填权”现象解释为确定性套利。
