---
name: skill-a-share-dividend-arb-production
description: 当用户需要查询已发布的 A 股现金分红除息事件结果、快速验证根据A股分红除息构建“除息前抢权”或“除息后填权”策略的历史回测效果及策略的有效性时，使用此只读 production skill。它离线读取已验证 Parquet 和 manifest，不调用 Panda data，不生成交易指令。
tags: [quant, production, a-share, dividend, event-driven, read-only]
---

# A 股现金分红除息事件研究 Production

## 定位

- 只读本地已发布快照，不联网、不调用 Panda data、不修改文件。
- 主结果是逐事件独立回测，包括真实交易成本净收益。
- 辅助结果是严格动态 \(N_t\) 日历时间研究聚合。
- 该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。
- “套利”是课题名称，不表示无风险或确定收益。

## 触发场景

当用户提出以下需求时触发：

- 查看 “除息前抢权”或“除息后填权”历史事件表现分布；
- 比较毛收益、红利税调整后交易成本前收益和真实交易成本净收益；
- 查看根据A股分红除息构建事件套利策略的历史回测情况；
- 查询某日或某区间A股分红事件构成与权重；

不用于：

- 刷新 Pandadata 数据；
- 修改事件库或研究规则；
- 自动下单、仓位建议或无条件买卖结论；
- 把辅助聚合包装为真实资金业绩。

## 只读数据

必须校验并读取：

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

分析契约必须为：

```text
analysis_schema_version = 3.0.0
```

版本、哈希、行数或必需文件不匹配时立即失败，不得回退到旧口径。

## 命令

### stats

返回逐事件主结果的年度简表：

```bash
python scripts/query.py stats --mode both
python scripts/query.py stats --mode pre --start-date 20250101
python scripts/query.py stats --mode post --min-yield 0.025
```

默认持有期为除息后第5个交易日开盘，即 T+5。未传 `--min-yield` 时，只统计合格且满足冻结默认规则的已完成事件：`pre` 按税后预估息率不低于2%，`post` 按税前机械除息幅度不低于2%。2% 是参考历史分布后取整得到的固定研究门槛。显式传入 `--min-yield` 时，以该值替代默认2%门槛，但仍强制事件合格。

流动性、ST、停牌、无成交、一字涨跌停、公告可用时点等过滤不变；红利税、佣金、滑点、卖出印花税和 T+5 退出规则也不变。

`historical_event_stats` 按 `ex_date` 年份和 `all` 分组，每行只包含：

```text
mode, period, holding_days, event_count,
gross_mean,
net_mean, net_median, net_std, net_win_rate,
net_q05, net_q25, net_q75, net_q95,
net_min, net_max
```

默认简表不展示样本类别、红利税调整后交易成本前中间行、置信区间、随机种子或审计计数。完整事件统计与审计详情仍保留在 `reports/metrics.json`。

### research

返回日历时间辅助聚合：

```bash
python scripts/query.py research --mode both --holding-days 5
python scripts/query.py research --mode pre --start-date 20250101 --end-date 20260724
```

支持的核心参数：

- `--mode pre|post|both`
- `--holding-days`
- `--start-date`
- `--end-date`
- `--min-yield`
- 允许的显式费率覆盖

`research` 必须把动态 \(N_t\) 结果写入顶层 `calendar_time_research.modes`。逐事件主统计使用顶层 `historical_event_stats`，不嵌入该辅助区块。未指定门槛时使用 manifest 冻结规则。

### constituents

查询指定日期或区间的研究构成：

```bash
python scripts/query.py constituents --date latest --mode both
python scripts/query.py constituents --start-date 20260101 --end-date 20260331 --mode pre
python scripts/query.py constituents --date 20260615 --ts-code 600000.SH
```

该命令只读取 `research_constituents.parquet`，不重新计算或修改研究结果。它返回 manifest 中冻结的持有期、研究配置和红利税参数；禁止传入任何费率覆盖，以免把构建期产物错误标注为另一套假设。日期过滤不重设已存指数基点。

## 两层结果

### 逐事件独立回测

每个事件独立报告：

- `gross_return`
- `tax_adjusted_before_trading_cost_return`
- `net_return`

`net_return` 继续包含真实佣金、滑点、卖出印花税，以及 `pre` 适用红利税。它是评价事件规则的主结果。

### 动态 N_t 日历时间聚合

每日研究区间起点：

```text
N_t = 全部活跃、合格且满足默认冻结规则的事件数
w_t = min(5%, 1/N_t)
invested_fraction_t = N_t × w_t
cash_fraction_t = 1 - invested_fraction_t
```

必须遵守：

1. 所有符合条件的活跃事件都参与，没有名额、优先级或跳过。
2. 相同股票的不同事件独立参与。
3. 每日按新 \(N_t\) 无成本重构。
4. 不计佣金、滑点、印花税或重构成本。
5. 只输出 `gross` 和 `tax_adjusted_before_trading_cost` 聚合序列。
6. \(N_t=0\) 时保留完整交易日、0收益和100%现金权重。

向用户展示聚合指标时，必须同时说明它们只是研究描述，不是可执行绩效。

该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。

5% 是 `3.0.0` 方法冻结的上限，不是可调参数。日历只接受 `benchmark.parquet` 的 `is_trade=1` 行；每个区间的 `date` 与 `next_date` 必须有精确原始未复权开盘价。缺失时立即失败，禁止工作日历兜底或前向填价。

## 样本标签

以下标签只用于 `reports/metrics.json` 和方法审计，不属于默认 `stats` 简表，也不得默认向用户展开：

- `rule_period`：2021-01-01～2024-12-31；
- `method_revision_backtest`：2025-01-01～2026-07-24，仅为方法修订回溯诊断；
- `forward`：2026-07-27起。

当前 `forward` 为空时属于有效空结果，必须说明尚无完成观察；不得用回溯数据代替，也不得称2025—2026为纯样本外。

## 标准输出

固定顶层结构：

```json
{
  "metadata": {},
  "assumptions": {},
  "opportunities": [],
  "historical_event_stats": [],
  "calendar_time_research": {},
  "warnings": []
}
```

`research` 命令的 `calendar_time_research` 包含分类声明、计算口径和 `modes.pre/post`；每个模式包含选择计数、日历诊断、两种描述性序列指标，以及可选的宽表 `daily` 行。`constituents` 命令在同一区块返回已发布的宽表 `daily` 与 `constituents`。其余固定顶层键保留为空或由各自查询命令使用。

空结果使用空数组或空对象；不可观察数值用 `null`，不得填零。

## Agent 响应规则

1. 先说明数据截止日、模式、有效2%门槛或显式覆盖值、T+5持有期和分析版本。
2. 默认先展示 `historical_event_stats` 的年度与 `all` 简表，再展示辅助聚合。
3. 同时展示 `gross` 与 `tax_adjusted_before_trading_cost` 聚合，不生成聚合交易成本后结果。
4. 披露 \(N_t\)、研究敞口、现金权重、无活跃事件天数和同股票重叠事件。
5. 原样保留数据修订、未完成退出、前瞻样本为空等警告。
6. 不输出“买入”“卖出”“建议配置”等无条件指令。
7. 样本标签、税后交易成本前事件统计、置信区间、随机种子和审计计数只在用户明确要求审计详情时从 `reports/metrics.json` 解释，不得混入默认简表。

## 失败条件

以下任一情况返回结构化错误并停止解释：

- manifest 或文件哈希不一致；
- `analysis_schema_version` 不是 `3.0.0`；
- 日构成数量不等于 \(N_t\)；
- 权重不是 `min(5%,1/N_t)`；
- 试图把冻结的5%方法上限作为参数覆盖；
- 权重合计、研究敞口和现金权重无法对账；
- 构成贡献之和不等于日聚合收益；
- 交易日历包含非 `is_trade=1` 日期，或任一事件区间端点缺少精确原始开盘价；
- 使用工作日历兜底或前向填价；
- 辅助聚合出现交易费、滑点、印花税或重构成本；
- 逐事件净收益缺少真实交易成本；
- 样本标签被错误替换或 `forward` 被回溯数据填充。
