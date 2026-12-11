# lynch-peg-hunter 数据接口口径

## 数据来源

正式输入必须来自 PandaAI data，或由调用方传入已经从 PandaAI data 拉取并清洗后的标准结构化数据。离线测试只使用 `scripts/build.py` 内置样例，不作为正式生产数据。

## PandaAI data A 股接口

| 用途 | 接口 | 说明 |
|---|---|---|
| 交易日历 | `panda_data.get_trade_cal` | 生成每月首个交易日和前一交易日评分日期。 |
| 在售股票列表 | `panda_data.get_trade_list` | 生成每个评分日的 A 股全市场股票池。 |
| 复权价格 | `panda_data.get_stock_daily_pre` | 计算调仓期收益，默认使用前复权收盘价。 |
| 市值因子 | `panda_data.get_factor` | 传 `factors=["market_cap"]`，用于构造 PE。 |
| 财务季度报告 | `panda_data.get_fina_reports` | 使用季度净利润、扣非净利润、营收、经营现金流、权益、货币资金。 |

`最新接口文档.md` 的 A 股章节未提供买卖建议一致预期接口，也未提供 A 股 `mktfin_indicator/metric`。A 股回测只调用上表 A 股接口，处理方式为：

- 推荐一致性：生成 `recommendations_num=0` 的中性占位，分析师一致性子分为 0。
- PE：`get_factor.market_cap / get_fina_reports` 推导的 TTM 扣非净利润。
- PEG：优先使用 `pe_ttm / profit_growth_pct`。

## 建议字段

### 买卖建议一致预期

| 逻辑字段 | PandaAI data 字段或别名 |
|---|---|
| 股票代码 | `symbol` |
| 强买数量 | `strong_buy_num` |
| 买入数量 | `buy_num` |
| 持有数量 | `hold` |
| 卖出数量 | `sell_num` |
| 强卖数量 | `strong_sell_num` |
| 无意见数量 | `no_opinion_num` |
| 覆盖总数 | `recommendations_num` |
| 均值/中位数 | `mean`、`median` |

### 市场财务估值指标

| 逻辑字段 | 优先字段 |
|---|---|
| 数据日期 | `date` |
| 财报截止日期 | `period_end_date` |
| PEG | `curr_peg_ttm`、`curr_peg_issue_ttm`、`curr_peg`、`curr_peg_issue` |
| PE | `curr_pe_dil_excl_ttm`、`curr_pe_basic_excl_ttm`、`curr_pe_dil_incl_ttm`、`curr_pe_basic_incl_ttm` |
| PB | `curr_pb`、`curr_pb_issue` |
| 现金及短期投资占市值 | `curr_cash_to_mcap_ratio` |
| 股价/每股自由现金流 | `curr_price_to_fcf_pershr_ttm`、`curr_price_to_fcf_pershr_issue_ttm` |
| 股价/每股经营现金流 | `curr_price_to_ocf_pershr_ttm`、`curr_price_to_ocf_pershr_issue_ttm` |
| EV/Revenue | `curr_ev_to_rev_ttm`、`curr_ev_to_rev` |

### 财务季度报告

| 逻辑字段 | 优先字段 |
|---|---|
| 股票代码 | `symbol` |
| 公告日期 | `date` |
| 报告季度 | `quarter` |
| 报告截止日期 | `period_end_date`、`end_date` |
| 营业收入 | `operating_revenue` |
| 归母净利润 | `np_parent_owners` |
| 扣非净利润 | `net_profit_cut` |
| 经营现金流净额 | `net_operate_cashflow` |
| EPS | `eps_cut_epscut`、`basic_eps` |
| 净利润同比 | `ne_t_minority_ty_yoy`、`np_parent_minority_pany_yoy` |
| 收入同比 | `operating_revenue_yoy` |
| 经营现金流同比 | `net_operate_cash_flow_yoy` |
| EPS 同比 | `eps_cut_yoy`、`basic_eps_yoy` |

如果 `get_fina_reports` 未返回同比字段，BUILD 使用最新季度与上一年同季度计算同比。上一年同季度基数必须为正，否则不计算该增长率。

## 调用示例

```python
from scripts.build import run

result = run({
    "as_of_date": "2026-07-18",
    "recommendation": recommendation_df,
    "market_finance": market_finance_df,
    "fina_reports": fina_reports_df,
})

signals = result["signals"]
```

轻量月度回测：

```bash
python scripts/backtest.py --signals path/to/signals.parquet --prices path/to/prices.parquet --start-date 20240101 --end-date 20260716 --top-n 20
python scripts/generate_html_report.py --output-dir backtest-output
```

简版回测脚本不负责实时拉取 PandaAI data，也不负责全市场评分；调用方需要先准备：

- `signals`：包含 `score_date`/`trade_date`/`date`、`symbol`、`lynch_score`，可选 `peg`、`stock_name`、`signal`。
- `prices`：包含 `date`、`symbol`、`close`，可选 `name`、`trade_status`。

运行 live 模式前需要在项目根目录配置：

```text
PANDA_DATA_USERNAME=...
PANDA_DATA_PASSWORD=...
```

## 数据质量要求

- `symbol` 必须存在且非空。
- BUILD 直接传入模式下，市场财务指标、买卖建议、财务报告三类输入均不能为空。
- `as_of_date` 存在时，财务报告只允许使用公告日期不晚于该日期的数据。
- PE、增长率、PEG、净利润为非正或缺失时不得输出 `buy`。
- 输出 `signal` 只能为 `buy`、`watch`、`avoid`。
