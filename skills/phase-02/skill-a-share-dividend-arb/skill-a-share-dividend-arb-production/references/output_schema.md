# Production JSON 与研究产物契约

`scripts/query.py` 只向标准输出写一个 UTF-8 JSON 对象。固定顶层键与当前实现一致：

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

- `calendar_time_research` 是动态 \(N_t\) 辅助研究的唯一顶层区块；
- 当前命令不使用的区块保留为空数组或空对象；
- 日期统一为 `YYYYMMDD`，收益率、费率和权重为小数；
- 不可观察值为 `null`，不得填零；
- 事件表由 `schema_version` 管理；
- 研究输出只接受 `analysis_schema_version: "3.0.0"`。

默认冻结机会门槛为：`pre` 税后预估息率2%，`post` 税前机械除息幅度2%。两者均为参考历史分布后取整得到的固定研究门槛。除门槛外，原有合格性过滤、税费和 T+5 退出规则不变。

## 1. metadata

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `command` | string | `opportunities`、`stats`、`research` 或 `constituents` |
| `status` | string | `ok`、`partial`、`empty` 或 `error` |
| `skill` | string | production skill 名称 |
| `schema_version` | string | 事件数据库版本 |
| `analysis_schema_version` | string | 查询代码要求的版本，必须为 `3.0.0` |
| `artifact_analysis_schema_version` | string | manifest 中产物版本，必须同为 `3.0.0` |
| `data_as_of` | string | 快照唯一截止日 |
| `data_range` | object | 数据范围和方法治理边界 |
| `database_rows` | integer | 事件库行数 |
| `data_dir` | string | 实际只读目录 |
| `filters` | object | 本次命令生效的参数 |

`error` 至少包含 `command` 和 `status`，详细原因写入 `warnings`。

## 2. assumptions

每次成功查询必须明确：

- `research_only: true`；
- `price_basis: "raw_unadjusted"`；
- `pre` 登记日开盘进入并取得一次现金红利；
- `post` 除息日开盘进入且不取得本次红利；
- 逐事件成本来自 manifest 默认值和允许的显式覆盖；只读 `constituents` 命令例外：它拒绝所有费率覆盖，并原样披露构建期参数；
- 动态聚合是描述性因子式研究，不是自融资、可执行或交易仿真；
- 事件区间为 `date` 开盘至 `next_date` 开盘；
- 日历只来自 `benchmark.parquet` 的 `is_trade=1` 行；
- 每个活跃事件在两个区间端点都必须有精确原始未复权开盘价；
- 禁止工作日历兜底和前向填价；
- `event_weight = min(0.05, 1/N_t)`；
- `invested_fraction = N_t × event_weight`；
- `cash_fraction = 1 - invested_fraction`；
- 所有活跃合格默认规则事件参加；
- 同股票重叠事件保持独立；
- 每日无成本重构，不生成交易；
- 聚合不计佣金、滑点、印花税或重构成本；
- 聚合只产生 `gross` 和 `tax_adjusted_before_trading_cost` 两种观察口径。

5% 上限是 `3.0.0` 冻结方法，不是查询参数。任何覆盖请求都必须拒绝；修改上限需要新分析版本和新的未来观察起点。

该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。

## 3. 收益字段命名

必须区分事件级字段和统计标签。

### 事件级字段

```text
gross_return
tax_adjusted_before_trading_cost_return
net_return
```

- `gross_return`：税前现金口径；
- `tax_adjusted_before_trading_cost_return`：红利税调整后、交易成本前；
- `net_return`：继续扣除真实佣金、滑点和卖出印花税。

### 底层审计统计

`reports/metrics.json` 可保留 `gross`、`tax_adjusted_before_trading_cost`、`net` 三种完整事件统计及内部样本标签。这些属于底层审计详情，不是默认 `stats` 用户输出，不得混入年度简表。

### 日历时间宽表字段

日表使用：

```text
gross_return
tax_adjusted_before_trading_cost_return
gross_index
tax_adjusted_before_trading_cost_index
```

构成表使用：

```text
gross_event_return
tax_adjusted_before_trading_cost_event_return
gross_contribution
tax_adjusted_before_trading_cost_contribution
```

## 4. opportunities

每行代表一个“事件 × 模式”的研究候选。默认只包含达到 manifest 冻结2%门槛的合格事件；`pre` 使用税后预估息率，`post` 使用税前机械除息幅度。未来价格保持 `null`。该区块不是交易指令。

核心字段包括 `event_id`、`ts_code`、`stock_name`、`mode`、公告/登记/除息/派息日、每股现金、预估收益率、20日流动性、预计入退场日、合格状态、默认规则状态、风险原因和 `data_as_of`。

## 5. historical_event_stats

`stats` 默认 T+5。未传 `--min-yield` 时只统计 `mode_default_rule=True` 的合格已完成事件；当前冻结规则等价于 `pre` 税后预估息率不低于2%、`post` 税前机械除息幅度不低于2%。显式 `--min-yield` 替代默认2%门槛，但仍强制 `eligible=True`。

该列表按 `ex_date` 年份及 `all` 分组；`all` 必须直接使用全期间已完成事件重新计算，不能由年度统计平均得到。每行字段严格固定为：

```json
{
  "mode": "pre",
  "period": "2025",
  "holding_days": 5,
  "event_count": 119,
  "gross_mean": 0.008,
  "net_mean": 0.006,
  "net_median": 0.002,
  "net_std": 0.031,
  "net_win_rate": 0.55,
  "net_q05": -0.041,
  "net_q25": -0.010,
  "net_q75": 0.018,
  "net_q95": 0.061,
  "net_min": -0.12,
  "net_max": 0.15
}
```

唯一允许的15个字段为：

```text
mode, period, holding_days, event_count,
gross_mean,
net_mean, net_median, net_std, net_win_rate,
net_q05, net_q25, net_q75, net_q95,
net_min, net_max
```

默认列表不得出现 `sample`、`return_type`、红利税调整后交易成本前统计行、置信区间、随机种子、未完成退出计数或其他审计计数。内部 `rule_period`、`method_revision_backtest`、`forward` 标签如继续保留，只能存在于 `reports/metrics.json` 供审计，并且 Agent 不得默认展示。

`metadata.filters` 可保留选择计数，并必须说明 `grouping_date: "ex_date"`、有效门槛值及其来自 `mode_default_rule` 还是显式 `--min-yield`。

## 6. research 命令

```bash
python scripts/query.py research --mode both --holding-days 5
python scripts/query.py research --mode pre --start-date 20250101 --end-date 20260724
```

该命令填充：

```text
calendar_time_research
├── classification
├── is_portfolio_backtest
├── is_self_financing_simulation
├── is_executable_strategy_result
├── interpretation_warning
├── calculation
└── modes
    ├── pre
    └── post
```

每个模式包含：

- `holding_days`
- `selection_rule`
- `selection_counts`
- `calendar_diagnostics`
- `descriptive_series_statistics.gross`
- `descriptive_series_statistics.tax_adjusted_before_trading_cost`
- `daily`

`daily` 只有传入 `--include-daily` 才返回；每项就是 `research_daily.parquet` 的宽表行。`research` 不把逐事件统计重复嵌入 `calendar_time_research`。

描述性序列指标包括区间起止、区间数、累计研究指数变化、年化均值、年化波动、描述性 Sharpe、最大描述性指数回撤、平均区间收益和正收益区间比例。它们只描述研究指数。

该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。

## 7. constituents 命令

```bash
python scripts/query.py constituents --date latest --mode both
python scripts/query.py constituents --start-date 20260101 --end-date 20260331 --mode pre
```

该命令只读已发布的两张研究 Parquet，并填充：

```text
calendar_time_research
├── classification
├── is_portfolio_backtest
├── is_self_financing_simulation
├── manifest_hash_verified
├── sources
├── artifact_parameters
├── calculation
├── query
├── daily_scope
├── index_anchor
├── daily_row_count
├── constituent_row_count
├── daily
└── constituents
```

`--ts-code` 和 `--event-id` 只缩小构成行，不改变日表的完整事件总体。无活跃事件日期可返回空构成和有效日表零敞口行。

`artifact_parameters` 必须回传构建期的 `holding_days`、研究配置和红利税参数。`constituents` 禁止佣金、滑点、印花税或红利税覆盖。`index_anchor` 必须说明：日期筛选只切片，不会把存储的 `gross_index` 或 `tax_adjusted_before_trading_cost_index` 在查询起点重新归一为1。

## 8. research_daily.parquet

实际是一行一个 `date × mode` 的宽表，不按收益口径拆行。

主键：

```text
mode × date
```

必需列与 `research.py` 一致：

| 字段 | 含义 |
| --- | --- |
| `date` | 区间起点交易日 |
| `next_date` | 区间终点交易日 |
| `mode` | `pre` 或 `post` |
| `active_event_count` | \(N_t\) |
| `event_weight` | 冻结规则 `min(0.05,1/N_t)` |
| `invested_fraction` | \(N_t × event_weight\) |
| `cash_fraction` | `1 - invested_fraction` |
| `gross_return` | 区间毛聚合收益 |
| `tax_adjusted_before_trading_cost_return` | 区间税后现金、交易成本前聚合收益 |
| `gross_index` | 毛研究指数 |
| `tax_adjusted_before_trading_cost_index` | 税后现金、交易成本前研究指数 |
| `entries_at_interval_start` | 区间起点进入事件数 |
| `exits_at_interval_end` | 区间终点结束事件数 |

## 9. research_constituents.parquet

实际是一行一个 `mode × date × event_id` 的宽表，两种收益和贡献并列。

主键：

```text
mode × date × event_id
```

必需列与 `research.py` 一致：

| 字段 | 含义 |
| --- | --- |
| `date` / `next_date` | 开盘到下一交易日开盘的区间 |
| `mode` | `pre` 或 `post` |
| `event_id` | 事件唯一键 |
| `ts_code` / `name` | 股票标识 |
| `entry_date` / `exit_date` | 事件观察边界 |
| `status` | `completed` 或 `pending` |
| `tax_adjustment_provisional` | 未完成 `pre` 的税额是否暂按短期税率 |
| `start_open` / `next_open` | 两端精确原始未复权开盘价 |
| `gross_cash_per_share_applied` | 本区间实际计入的税前每股现金 |
| `after_tax_cash_per_share_applied` | 本区间实际计入的税后每股现金 |
| `event_weight` | 当日统一事件权重 |
| `gross_event_return` | 事件区间毛收益 |
| `tax_adjusted_before_trading_cost_event_return` | 事件区间税后现金、交易成本前收益 |
| `gross_contribution` | 毛加权贡献 |
| `tax_adjusted_before_trading_cost_contribution` | 税后现金、交易成本前加权贡献 |

相同股票可在同日出现多行，只要 `event_id` 不同。

## 10. research_aggregation.svg

实际只有三个面板：

1. `tax_adjusted_before_trading_cost_index`；
2. 区间起点 `active_event_count`（\(N_t\)）；
3. `invested_fraction`（研究敞口）。

现金比例由 `1 - invested_fraction` 推导，不另设面板。SVG 不包含独立回撤、现金或基准面板，也不得宣称包含这些面板。标题明确标注“非仿真回测：每日无成本重构，仅供观察评估”。

## 11. 必须通过的对账

1. 只接受 `benchmark.parquet` 的 `is_trade=1` 日期，至少形成两个连续真实交易日。
2. 禁止工作日历兜底。
3. 每个活跃事件的 `start_open`、`next_open` 必须是正的精确原始未复权开盘价。
4. 任何可观察价格缺口失败即关闭，禁止前向填价。
5. 日表 `mode × date` 唯一。
6. 构成表 `mode × date × event_id` 唯一。
7. 每日日表 `active_event_count` 等于构成行数。
8. `event_weight` 严格等于冻结的 `min(0.05,1/N_t)`；5% 不可覆盖。
9. `invested_fraction = N_t × event_weight`。
10. `cash_fraction = 1 - invested_fraction`。
11. \(N_t=0\) 时两种日收益为0、研究敞口为0、现金比例为1。
12. `gross_contribution` 合计等于日表 `gross_return`。
13. `tax_adjusted_before_trading_cost_contribution` 合计等于对应日表收益。
14. 两种日收益分别累乘得到同一行对应的两条指数。
15. 相同股票重叠事件不得按 `ts_code` 去重。
16. 辅助聚合中不得出现佣金、滑点、印花税或重构成本。
17. 逐事件 `net_return` 必须继续包含真实交易成本。
18. manifest 必须登记三项研究产物及 `analysis_schema_version: "3.0.0"`。

任一失败均返回结构化错误，不能输出部分可信结论。

## 12. reports 文件

```text
reports/metrics.json
reports/backtest_report.md
reports/research_daily.parquet
reports/research_constituents.parquet
reports/research_aggregation.svg
```

manifest 必须登记文件 SHA-256、行数或大小。

`reports/metrics.json` 保留完整事件统计、中间收益口径、内部样本标签、置信区间、随机种子和审计计数。这些详情不进入默认 `historical_event_stats` 简表；Agent 默认必须先展示简表，仅在用户明确要求审计详情时再解释底层指标。

## 13. warnings 与退出码

- `warnings` 始终为字符串数组；
- `forward` 为空、事件退出未完成、数据版本链不完整或可选参照缺失时必须警告；
- 有效空结果退出码为0且状态为 `empty`；
- 参数、schema、哈希、日历、开盘价或对账失败退出码为3；
- 命令语法错误退出码为2；
- 未预期程序异常退出码为1。

调用方必须同时检查退出码、`metadata.status` 和 `warnings`。
