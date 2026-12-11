# A 股现金分红除息事件研究（开发 BUILD）

本目录构建、校验并发布 A 股现金分红除息事件研究。它把 Panda data 的现金分红事件与原始不复权行情对齐，分别研究除息前持有（`pre`）和除息后价格修复（`post`）。主结果是逐事件独立回测；辅助结果是严格动态 \(N_t\) 的日历时间研究聚合。

该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。“套利”是课题名称，不代表无风险或必然盈利。

## 目录

```text
skill-a-share-dividend-arb/
├── SKILL.md
├── README.md
├── requirements.txt
├── .gitignore
├── references/
│   ├── data_guide.md
│   └── methodology.md
└── scripts/
    ├── core.py
    ├── research.py
    ├── build.py
    ├── backtest.py
    ├── validate.py
    └── test.py
```

- [SKILL.md](SKILL.md)：Agent 执行入口与硬约束。
- [references/data_guide.md](references/data_guide.md)：接口、字段、现金单位、日期和数据质量。
- [references/methodology.md](references/methodology.md)：事件收益、税费、动态 \(N_t\) 聚合与样本治理。
- `scripts/core.py`：认证、事件构造、税费、收益及交易约束的共享实现。
- `scripts/research.py`：动态 \(N_t\) 日历时间研究聚合的唯一实现。
- `scripts/build.py`：拉取数据、构建暂存产物、验收后原子发布。
- `scripts/backtest.py`：生成逐事件主统计、辅助研究聚合、报告与图形。
- `scripts/validate.py`：对数据、收益、日历、研究聚合和发布文件执行 fail-closed 校验。
- `scripts/test.py`：合成单元测试及可选 Panda data 接口冒烟测试。

## 安装

使用 Python 3.10+。本任务锁定精确依赖版本；`panda-data==0.0.9` 的发布元数据与已验证的 NumPy 版本存在上限冲突，因此按仓库要求安装：

```bash
python -m pip install --no-deps -r requirements.txt
python scripts/test.py
```

只设置：

```powershell
$env:PANDA_DATA_USERNAME = "你的账号"
$env:PANDA_DATA_PASSWORD = "你的密码"
```

不得把凭据写入代码、配置、日志或提交材料。

## 构建与发布

```bash
python scripts/build.py refresh --as-of-date latest
```

成功后 sibling production 目录包含：

```text
../skill-a-share-dividend-arb-production/
├── database.parquet
├── benchmark.parquet
├── manifest.json
└── reports/
    ├── metrics.json
    ├── backtest_report.md
    ├── research_daily.parquet
    ├── research_constituents.parquet
    └── research_aggregation.svg
```

开发复核：

```bash
python scripts/test.py
python scripts/validate.py --database ../skill-a-share-dividend-arb-production/database.parquet --benchmark ../skill-a-share-dividend-arb-production/benchmark.parquet --manifest ../skill-a-share-dividend-arb-production/manifest.json --metrics ../skill-a-share-dividend-arb-production/reports/metrics.json
```

指定历史截面：

```bash
python scripts/build.py refresh --as-of-date 2025-12-31
```

不联网重算已验证快照：

```bash
python scripts/build.py rebacktest
```

真实接口冒烟测试：

```bash
python scripts/test.py --live-smoke
```

默认测试必须离线；任一构建、测试或校验失败都阻断发布并保留上一版 production。

## 数据口径

- 分红来源限于 `get_stock_cash_dividend` 与 `get_stock_dividend`，后者仅保留纯现金分红。
- 两个接口用于互补与对账，不得把同一事件的金额相加。
- 行情使用 `get_stock_daily` 原始、不复权价格。
- 交易日和基准来自 `get_trade_cal` 与 `get_index_daily`。
- `gross_cash_per_share = div_cash_gross / round_lot`。
- `round_lot` 是方案现金金额对应的股数基数，不是交易所买入整手。
- 只有 `pre` 取得本次现金红利；`post` 不取得。

## 主结果：逐事件独立回测

默认门槛固定为2%：

- `pre_estimated_net_yield >= 0.02`；
- `post_estimated_gross_yield >= 0.02`。

2%是参考2021—2024历史分布后采用的简洁整数门槛。流动性、停牌、涨跌停、税费、持有期和其他既有配置不变。

每个合格事件独立计算，不受同期事件数量或同股票其他事件影响：

```text
gross_return
tax_adjusted_before_trading_cost_return
net_return
```

- `gross_return` 使用税前现金红利。
- `tax_adjusted_before_trading_cost_return` 对 `pre` 现金红利应用适用红利税，但不扣交易成本。
- `net_return` 继续扣除真实佣金、滑点和卖出印花税。
- `post` 不计本次红利，但仍分别展示交易成本前与真实交易成本后结果。
- 退出不可成交时顺延至D20；仍无可成交价格时保留未完成状态，不能填零。

逐事件净收益是评价事件规则的第一依据。

默认人读结果只展示T+5，并分别对抢权和填权按除息日年份及全期间汇总：事件数、平均毛收益，以及净收益均值、中位数、样本标准差、胜率、5/25/75/95分位数、最大亏损和最大盈利。全期间从全部完成事件重新计算，不对年度结果做简单平均。

## 辅助结果：动态 N_t 日历时间聚合

每日研究区间起点定义：

```text
N_t = 所有活跃、合格、满足默认冻结规则的事件数
w_t = min(5%, 1/N_t)
invested_fraction_t = N_t * w_t
cash_fraction_t = 1 - invested_fraction_t
```

口径：

- 所有符合条件的活跃事件都参加，没有名额、优先级或跳过。
- 相同股票的重叠事件按独立 `event_id` 参加。
- 每日根据新的 \(N_t\) 无成本重构权重。
- 不计佣金、滑点、印花税或重构成本。
- 仅输出 `gross` 与 `tax_adjusted_before_trading_cost` 聚合序列。
- \(N_t=0\) 时保留完整交易日、100%现金权重和0聚合收益。

它用来观察事件横截面在日历时间上的共同表现，不用于表示真实可执行资金路径。

> 该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。

5% 是分析版本冻结的方法上限，不是可调参数。辅助聚合只使用 `benchmark.parquet` 中 `is_trade=1` 的真实交易日历；每个“区间起点开盘到下一交易日开盘”都要求两端存在精确原始未复权开盘价。缺失时失败即关闭，禁止用工作日历兜底或前向填价。

实际审计表采用宽表：

- `research_daily.parquet`：一行 `mode × date`，`gross_return`、`tax_adjusted_before_trading_cost_return`、两条研究指数、\(N_t\)、事件权重、研究敞口和现金比例均为并列列；
- `research_constituents.parquet`：一行 `mode × date × event_id`，两种事件日收益和两种加权贡献为并列列。

## 样本标签

以下标签仅用于机器可读审计，不进入默认年度统计表：

| 标签 | 日期 | 用途 |
| --- | --- | --- |
| `rule_period` | 2021-01-01～2024-12-31 | 冻结事件筛选规则 |
| `method_revision_backtest` | 2025-01-01～2026-07-24 | 方法修订回溯诊断 |
| `forward` | 2026-07-27起 | 新方法前瞻观察 |

当前 `forward` 为空是允许的，但必须明确披露，不能用回溯记录代替。分析契约固定为 `analysis_schema_version: "3.0.0"`。

## 完成定义

1. 现金单位、日期、原始价格和事件唯一键通过验证。
2. `pre`、`post` 的逐事件三种收益口径完整。
3. 动态 \(N_t\) 构成包含全部活跃合格默认规则事件。
4. 每日满足 `invested_fraction = N_t × w_t` 和 `cash_fraction = 1 - invested_fraction`。
5. 固定2%门槛和年度主结果在 manifest、指标、报告和查询中一致；详细样本标签只保留用于审计。
6. 两张研究 Parquet 按实际主键和宽表列相互对账；SVG 只展示税后现金、交易成本前研究指数、\(N_t\) 与研究敞口 `invested_fraction`，现金比例由 `1 - invested_fraction` 得到。
7. 输出明确声明日历时间聚合不是自融资、可执行或交易仿真结果。

本项目只用于研究与工程验证，不构成投资、税务或法律建议。
