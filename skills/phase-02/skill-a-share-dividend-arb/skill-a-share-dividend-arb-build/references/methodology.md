# A 股现金分红除息事件研究方法论

## 1. 目标与边界

研究现金分红除息事件前后的价格与现金收益，区分：

1. 逐事件独立回测：主结果，用于评价单个事件规则；
2. 严格动态 \(N_t\) 日历事件策略回测：辅助结果，用于观察模拟策略表现。

第二类结果类似因子研究，不是自融资账户、可执行策略或交易仿真。其累计收益、年化指标和回撤仅描述数学聚合后的历史观察，不能直接解释为投资者能够复制的资金曲线。

“套利”是课题名称，不表示无风险、确定利润或交易建议。

## 2. 事件与模式

只研究唯一匹配为纯现金分红的 A 股事件。

事件键：

```text
event_id = ts_code | announcement_date | record_date | ex_date
```

### pre：除息前持有

- 信号形成：登记日前一交易日收盘后；
- 进入观察：股权登记日开盘；
- 取得本次现金红利；
- 默认终点：除息后第5个交易日开盘；
- 可配置终点：D0～D20。

### post：除息后价格修复

- 信号形成：除息日前一交易日收盘后；
- 进入观察：除息日开盘；
- 不取得本次现金红利；
- 默认终点：D+5开盘；
- 可配置终点：D+1～D+20，遵守A股T+1。

两个模式分别统计，不得根据结果好坏事后切换。

## 3. 数据和可得性

- 现金方案来自 `get_stock_cash_dividend`。
- 方案类型来自 `get_stock_dividend`，仅保留纯现金。
- 股票路径来自 `get_stock_daily` 原始、不复权 OHLC。
- 日期偏移来自 `get_trade_cal`。
- `benchmark.parquet` 中 `is_trade=1` 的记录是辅助聚合唯一允许的真实交易日历。

每股税前现金：

```text
gross_cash_per_share = div_cash_gross / round_lot
```

不得把 `div_cash_gross` 直接当每股金额，不得把方案金额基数 `round_lot` 当成交易所买入整手。

公告最早从公告后的下一交易日可用。未来尚未发生的行情字段必须为空。当前数据源快照不提供完整的条款修订时间戳链，因此无法独立证明后来更正从未回填；所有报告必须保留这项限制。

辅助聚合的每个区间固定为“`date` 开盘至 `next_date` 开盘”。活跃事件在两个端点都必须存在精确原始未复权开盘价；任一端点缺失立即失败。禁止使用通用工作日历兜底，也禁止以前值或其他价格前向填充。

## 4. 事件筛选

默认规则：

- 全 A 股；
- 纯现金分红；
- 入场前20个交易日成交额中位数不少于2,000万元；
- 排除 ST、停牌、无成交、无法买入或无法退出、日期冲突和价格异常；
- 规则必须在信号日可知；
- `pre` 按预计税后股息率排序；
- `post` 按预计税前机械除息幅度排序；
- `pre` 与 `post` 的默认阈值均固定为2%。该整数门槛参考2021—2024历史分布后取整，避免对历史数据精细调参。

阈值只控制事件是否满足默认规则，不根据辅助聚合结果反向优化。

## 5. 主结果：逐事件独立回测

每个事件单独计算，不受同期事件数量、同股票其他事件或研究聚合权重影响。

### 5.1 毛收益

`pre`：

```text
gross_return =
    (exit_price + gross_cash_per_share) / entry_price - 1
```

`post`：

```text
gross_return = exit_price / entry_price - 1
```

### 5.2 税后、交易成本前收益

`pre`：

```text
tax_adjusted_cash =
    gross_cash_per_share × (1 - applicable_dividend_tax_rate)

tax_adjusted_before_trading_cost_return =
    (exit_price + tax_adjusted_cash) / entry_price - 1
```

`post`：

```text
tax_adjusted_before_trading_cost_return = gross_return
```

### 5.3 真实交易成本净收益

逐事件 `net_return` 在适用的税后现金基础上继续扣除：

- 买入佣金0.03%；
- 卖出佣金0.03%；
- 买入滑点0.05%；
- 卖出滑点0.05%；
- 卖出印花税：2023-08-28前0.10%，当日起0.05%。

红利税默认按实际日历持有期：

- 不超过1个月：20%；
- 超过1个月且不超过1年：10%；
- 超过1年：0%。

不模拟最低5元佣金、过户费和冲击成本。覆盖费率时必须在输出中回显。

计划终点无法成交时，从请求的D日开始向后寻找首个可成交开盘，最晚D20。D20仍无法退出时，结果保持未完成并单独计数，不得写成0收益。

逐事件同时报告三种收益，其中 `net_return` 是唯一包含真实交易成本假设的口径。

### 5.4 默认展示

面向用户的主结果固定展示T+5，并按除息日年份及全期间汇总满足2%默认门槛的合格完成事件。每行展示：

- 事件数、平均毛收益；
- 净收益均值、中位数、样本标准差和胜率；
- 净收益5%、25%、75%、95%分位数；
- 最大亏损和最大盈利。

全期间指标必须由全部事件重新计算，不能对年度指标做简单平均。三类治理样本、税后交易成本前中间口径、均值置信区间及退出审计计数保留在机器可读审计结果中，不进入默认人读表。

## 6. 辅助结果：严格动态 N_t 日历时间研究聚合

### 6.1 活跃集合

对模式 \(m\) 和交易日研究区间起点 \(t\)，令：

```text
A_t = 所有已进入但尚未到达事件终点、
      数据合格且满足默认冻结规则的事件
N_t = |A_t|
```

所有 \(A_t\) 成员都参与：

- 没有名额、排队、优先级或现金不足跳过；
- 不按排名只取前若干；
- 相同 `ts_code` 的不同 `event_id` 仍是独立事件；
- 构成记录主键为 `mode × date × event_id`。

### 6.2 权重和研究敞口

当 \(N_t>0\)：

```text
w_t = min(5%, 1 / N_t)
invested_fraction_t = N_t × w_t
cash_fraction_t = 1 - invested_fraction_t
```

当 \(N_t=0\)：

```text
w_t = 0
invested_fraction_t = 0
cash_fraction_t = 1
```

每个成员在当日研究区间起点使用相同的 \(w_t\)。每日按新 \(N_t\) 重新构造，不延续前一日数量或权重。

5% 是当前方法版本冻结的上限，不是命令行或用户可调参数。改变该上限必须升级 `analysis_schema_version` 并重设未来观察起点。

### 6.3 聚合收益

设事件 \(i\) 在日期 \(t\) 的日路径收益为：

- \(r^{gross}_{i,t}\)：毛口径；
- \(r^{tax}_{i,t}\)：红利税调整后、交易成本前口径。

则：

```text
R_gross,t = Σ(i∈A_t) w_t × r_gross,i,t
R_tax_adjusted,t = Σ(i∈A_t) w_t × r_tax,i,t
```

现金余量收益固定为0。

聚合不扣佣金、滑点、印花税或任何每日重构成本，也不输出交易成本后聚合序列。原因是它只用于横截面研究；加入虚构的账户交易会造成错误的可执行性暗示。

`pre` 的现金红利只在事件日路径中计一次，`post` 不计本次红利。不得使用复权收益再加现金。

### 6.4 描述性指标

可分别对 `gross` 与 `tax_adjusted_before_trading_cost` 报告：

- 观察期累计复合值；
- 年化均值和波动率；
- Sharpe、Sortino、Calmar；
- 最大回撤；
- \(N_t\) 的均值、分位数和最大值；
- 平均/最大研究敞口、平均现金权重；
- 无活跃事件天数和最长连续区间；
- 同期沪深300观察结果。

这些指标只描述历史聚合，不是可执行绩效或实际资金收益。

面向用户展示时使用以下说明：

> 该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。

## 7. 样本治理

本节标签仅用于底层审计，不进入默认年度统计表。

| 标签 | 日期 | 解释 |
| --- | --- | --- |
| `rule_period` | 2021-01-01～2024-12-31 | 冻结事件选择规则 |
| `method_revision_backtest` | 2025-01-01～2026-07-24 | 方法修订后的回溯诊断 |
| `forward` | 2026-07-27起 | 新版方法的前瞻观察 |

要求：

- 不得以“纯样本外”或其他旧标签描述2025—2026区间。
- 当前 `forward` 没有完成事件时允许为空；统计字段为 `null`，并明确警告。
- 禁止把回溯记录填入 `forward`。
- 查看 `forward` 后若修改规则或聚合定义，必须升级分析版本并设定新的未来起点。
- 当前版本为 `analysis_schema_version: "3.0.0"`。

## 8. 审计产物

### research_daily.parquet

一行一个“日期 × 模式”，主键为：

```text
mode × date
```

实际宽表列为：

```text
date
next_date
mode
active_event_count
event_weight
invested_fraction
cash_fraction
gross_return
tax_adjusted_before_trading_cost_return
gross_index
tax_adjusted_before_trading_cost_index
entries_at_interval_start
exits_at_interval_end
```

两种收益及两条指数是同一行上的并列列，不使用 `return_type` 拆成长表。

### research_constituents.parquet

一行一个“日期 × 模式 × 事件”，主键为：

```text
mode × date × event_id
```

实际宽表列包括：

```text
date, next_date, mode, event_id, ts_code, name
entry_date, exit_date, status, tax_adjustment_provisional
start_open, next_open
gross_cash_per_share_applied
after_tax_cash_per_share_applied
event_weight
gross_event_return
tax_adjusted_before_trading_cost_event_return
gross_contribution
tax_adjusted_before_trading_cost_contribution
```

两种事件收益和两种加权贡献均为并列列，不按收益口径拆行。

同股票重叠事件允许同时存在，但 `event_id` 必须不同。

### research_aggregation.svg

实际只展示三个面板：

- `tax_adjusted_before_trading_cost_index`；
- 区间起点活跃事件数 `active_event_count`（\(N_t\)）；
- `invested_fraction`（研究敞口）。

现金比例恒等于 `1 - invested_fraction`，不另设面板。SVG 不宣称包含独立回撤、现金或基准面板。

标题和脚注必须声明其为研究聚合，不是自融资或可执行结果。

## 9. 校验

发布前必须检查：

1. 日表 `mode × date` 主键唯一，构成表 `mode × date × event_id` 主键唯一。
2. 每日构成行数等于 \(N_t\)。
3. 每个构成权重等于冻结的 `min(5%, 1/N_t)`。
4. 权重合计等于研究敞口，现金比例与敞口之和等于1。
5. 相同股票重叠事件没有因代码相同而被删除。
6. \(N_t=0\) 的日期仍存在，两种聚合收益均为0、现金比例为1。
7. 两种构成贡献分别合计到日表两种收益列。
8. 两条日收益分别累乘到同一行对应的指数列和发布指标。
9. 所有区间来自 `is_trade=1` 日历，且 `start_open`、`next_open` 是正的精确原始开盘价；不得兜底或填价。
10. 辅助聚合不存在佣金、滑点、印花税或重构成本字段。
11. 逐事件 `gross_return`、`tax_adjusted_before_trading_cost_return`、`net_return` 字段完整，且 `net_return` 仍包含真实交易成本。
12. 事件统计 `return_type` 只使用 `gross`、`tax_adjusted_before_trading_cost`、`net`。
13. manifest、报告和查询均为 `analysis_schema_version: "3.0.0"`。

任何不一致都必须阻断发布。

## 10. 风险披露

- 除权参考价调整不等于真实利润。
- 公告、登记日、除息日和派息日可能变更。
- 停牌、涨跌停、流动性和T+1影响事件可交易性。
- 红利税与投资者身份和持有期相关。
- 分红季节性和同股票重复事件会影响横截面相关性。
- IID bootstrap 可能低估同日或同发行人事件相关性。
- 日历时间聚合忽略重构成本，不应据此判断真实可实施收益。
- 历史观察不代表未来表现。
