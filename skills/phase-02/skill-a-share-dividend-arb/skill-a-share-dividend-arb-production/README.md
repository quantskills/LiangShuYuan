# A 股现金分红除息事件研究（Production）

这是只读客户使用版。它离线读取已经验证的 A 股现金分红事件快照，返回 `pre`、`post` 的逐事件独立收益，以及严格动态 \(N_t\) 的日历时间研究聚合。

逐事件结果是主结果，并继续报告真实交易成本净收益。辅助结果采用以下统一说明：该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。

## 安装

```bash
python -m pip install --no-deps -r requirements.txt
```

该版本不安装 `panda-data`，不需要账号密码，不调用网络。

## 文件

```text
skill-a-share-dividend-arb-production/
├── SKILL.md
├── README.md
├── requirements.txt
├── .gitignore
├── database.parquet
├── benchmark.parquet
├── manifest.json
├── scripts/
│   └── query.py
├── references/
│   └── output_schema.md
└── reports/
    ├── metrics.json
    ├── backtest_report.md
    ├── research_daily.parquet
    ├── research_constituents.parquet
    └── research_aggregation.svg
```

- `database.parquet`：一行一个规范现金分红事件。
- `benchmark.parquet`：完整交易日历与沪深300原始日线。
- `manifest.json`：数据截止日、样本边界、默认参数、分析版本和文件哈希。
- `metrics.json`：保留完整事件统计、样本标签、中间收益口径、置信区间和审计详情，不作为默认用户简表。
- `research_daily.parquet`：一行 `mode × date`；两种收益和两条指数是并列列。
- `research_constituents.parquet`：一行 `mode × date × event_id`；两种事件收益和贡献是并列列。
- `research_aggregation.svg`：只展示税后现金、交易成本前研究指数、\(N_t\) 和研究敞口 `invested_fraction`；现金比例为 `1 - invested_fraction`。

分析契约固定为 `analysis_schema_version: "3.0.0"`。

## 查询

### 逐事件年度简表

```bash
python scripts/query.py stats --mode both
python scripts/query.py stats --mode pre --start-date 20250101
python scripts/query.py stats --mode post --min-yield 0.025
```

`stats` 默认使用 T+5，并只统计合格、满足冻结门槛且已经完成退出的事件：

- `pre`：税后预估息率不低于2%；
- `post`：税前机械除息幅度不低于2%。

2% 是参考历史分布后取整得到的固定研究门槛。显式传入 `--min-yield` 时，该值替代默认2%，但不会放宽合格性要求。流动性、ST、停牌、无成交、一字涨跌停和公告时点过滤不变；红利税、佣金、滑点、卖出印花税与 T+5 退出规则也不变。

输出位于 `historical_event_stats`，按 `ex_date` 年份和 `all` 分组。每行固定为：

```text
mode, period, holding_days, event_count,
gross_mean,
net_mean, net_median, net_std, net_win_rate,
net_q05, net_q25, net_q75, net_q95,
net_min, net_max
```

默认简表不展示样本类别、红利税调整后交易成本前中间行、置信区间、随机种子或审计计数。底层 `reports/metrics.json` 继续保留完整详情。

### 研究结果

```bash
python scripts/query.py research --mode both --holding-days 5
python scripts/query.py research --mode post --holding-days 7 --start-date 20250101
python scripts/query.py research --mode pre --min-yield 0.02
```

`research` 返回：

- `gross` 日历时间聚合；
- `tax_adjusted_before_trading_cost` 日历时间聚合；
- 动态 \(N_t\)、研究敞口、选择计数、日历诊断与所有警告。

逐事件主统计位于固定顶层 `historical_event_stats`，不重复嵌入 `calendar_time_research`。

### 研究构成

```bash
python scripts/query.py constituents --date latest --mode both
python scripts/query.py constituents --start-date 20260101 --end-date 20260331 --mode pre
python scripts/query.py constituents --date 20260615 --event-id EVENT_ID
```

`constituents` 只查询已发布构成，不联网重算，并返回构建期冻结的持有期、研究配置与红利税参数。该命令拒绝所有费率覆盖；日期过滤后的两条指数仍保留完整历史的原始基点，不在查询区间重新归一为1。

## 逐事件主结果

每个事件独立报告：

```text
gross_return
tax_adjusted_before_trading_cost_return
net_return
```

- `gross_return`：使用税前现金红利的事件收益。
- `tax_adjusted_before_trading_cost_return`：`pre` 按适用红利税调整，但尚未扣交易成本；`post` 与毛收益相同。
- `net_return`：继续扣除佣金、滑点和卖出印花税，是唯一包含真实交易成本的收益。

逐事件结果不受同时活跃事件数量或相同股票其他事件影响。

## 动态 N_t 辅助聚合

```text
N_t = 当日全部活跃、合格且满足默认冻结规则的事件数
w_t = min(5%, 1/N_t)
invested_fraction_t = N_t × w_t
cash_fraction_t = 1 - invested_fraction_t
```

- 全部符合条件事件参加，没有名额、排序截断或跳过。
- 相同股票重叠事件按独立事件参加。
- 每日按新的 \(N_t\) 无成本重构。
- 不计佣金、滑点、印花税或重构成本。
- 只输出毛口径与红利税调整后交易成本前口径。
- 无活跃事件的日期仍保留，聚合收益为0、现金权重为1。

这一聚合用于描述事件横截面的日历时间表现，不表示真实买卖、资金约束或可实现收益。

该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。

5% 是 `3.0.0` 方法冻结的上限，不能通过查询参数修改。聚合只接受 `benchmark.parquet` 中 `is_trade=1` 的真实交易日历；每个“`date` 开盘到 `next_date` 开盘”区间都要求精确原始未复权开盘价。任一端点缺失即失败，禁止工作日历兜底和前向填价。

## 样本边界

下列标签仅供底层方法审计，不在默认 `stats` 年度简表中展示：

| 标签 | 日期 | 解释 |
| --- | --- | --- |
| `rule_period` | 2021-01-01～2024-12-31 | 事件规则设定期 |
| `method_revision_backtest` | 2025-01-01～2026-07-24 | 方法修订回溯诊断 |
| `forward` | 2026-07-27起 | 新版前瞻观察 |

当前 `forward` 没有完成事件时，命令可以成功返回空结果，但必须给出明确警告。不得把2025—2026结果称为纯样本外，也不得把它填入 `forward`。

## 输出结构

```json
{
  "metadata": {},
  "assumptions": {},
  "opportunities": [],
  "historical_event_stats": [],
  "calendar_time_research": {
    "classification": "descriptive_factor_style_calendar_time_aggregation",
    "calculation": {},
    "modes": {}
  },
  "warnings": []
}
```

`constituents` 命令在 `calendar_time_research` 中返回 `daily` 和 `constituents` 宽表数组。日期统一为 `YYYYMMDD`，费率和收益率均为小数。不可观察值为 `null`，有效空结果使用空数组或空对象。

## 正确解读

用户回答应按以下顺序：

1. 数据截止日、命令参数、有效2%门槛或显式覆盖值、T+5和分析版本；
2. 先展示按 `ex_date` 年度及 `all` 汇总的逐事件简表；
3. 日历时间辅助聚合；
4. \(N_t\)、研究敞口、现金权重和无活跃事件期；
5. 数据修订、未完成退出和前瞻样本状态警告；
6. 研究用途声明。

样本标签、税后交易成本前事件统计、置信区间、随机种子和审计计数只在用户明确要求时从 `reports/metrics.json` 解释。不得把辅助聚合称为真实账户业绩，不得生成自动交易指令。本工具不构成投资、税务或法律建议。
