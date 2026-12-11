# ETF 折溢价扫描数据口径

## 数据接口

| 表 | 接口 | 作用 |
|---|---|---|
| 申赎清单 | `panda_data.get_fund_etf_cr` | 获取最小申赎单位、现金差额、申赎状态等头信息 |
| 成分券 | `panda_data.get_fund_etf_constituents` | 获取成分券代码、数量、现金替代、停牌或可交易状态、估值价/替代金额 |
| ETF 日线 | `panda_data.get_fund_daily` | 获取 ETF 二级市场 close、amount、volume |
| A 股成分券日线 | `panda_data.get_stock_daily` | 为 A 股成分券补充 close、amount、trade_status，用于真实 basket IOPV 和停牌识别 |

本地 `panda_data` 包对这些基金接口有“废弃或未上线”警告。正式接入前必须运行：

```bash
python scripts/probe_schema.py --date 20260528 --symbol 510300.SH
```

并把实际返回字段映射到 `scripts/scan.py` 的 `FIELD_ALIASES`。A 股股票型 ETF 的成分券估值价由 `get_stock_daily` 补充；债券、黄金、跨境底层资产仍需后续接入对应估值源。

## 必需逻辑字段

### 申赎清单

| 逻辑字段 | 说明 |
|---|---|
| `fund_code` | ETF 代码 |
| `trade_date` | 交易日期 |
| `creation_unit` | 最小申赎单位对应 ETF 份额 |
| `cash_component` | 现金差额；若接口无该字段，可默认为 0，但必须在日志中可追踪 |
| `creation_status` | 申购是否可用 |
| `redemption_status` | 赎回是否可用 |

### 成分券

| 逻辑字段 | 说明 |
|---|---|
| `fund_code` | ETF 代码 |
| `trade_date` | 交易日期 |
| `component_code` | 成分券代码 |
| `quantity` | 每个最小申赎单位所需成分券数量 |
| `valuation_price` | 成分券估值价/收盘价；非现金替代成分必须有 |
| `cash_substitute_amount` | 现金替代金额；必须现金替代成分优先使用 |
| `cash_substitute_flag` | 现金替代标志 |
| `suspend_flag` / `trade_status` | 停牌状态；停牌视为必须现金替代 |
| `weight` | 成分权重，可选；缺失时由估值金额反推 |

### ETF 日线

| 逻辑字段 | 说明 |
|---|---|
| `fund_code` | ETF 代码 |
| `trade_date` | 交易日期 |
| `etf_close` | ETF 二级市场收盘价 |
| `amount` | ETF 成交额，用于 ETF leg 冲击成本估算 |
| `volume` | ETF 成交量，可选 |

## 清洗规则

- 三张表的 `trade_date` 必须一致。
- `creation_unit`、`etf_close`、`iopv` 必须大于 0。
- 同一 `(trade_date, fund_code, component_code)` 不允许重复。
- 非现金替代成分缺少估值价时，主表必须 `blocked`，不得填 0。
- 成分停牌时强制视为现金替代风险。
- `cash_substitution_ratio > 0.05` 的 ETF 必须剔除套利信号。
- 当 `creation_unit_value` 可用时，必须计算 `cr_implied_iopv = creation_unit_value / creation_unit` 并与自算 IOPV 复核。
- `iopv_rel_diff > 0.05` 的 ETF 必须 `blocked`，不得输出套利信号。
- 当 `cash_component != 0` 且存在实际现金替代金额时，若接口口径未确认现金差额是否已包含替代金额，必须标记 `cash_component_overlap_risk` 并阻断套利信号。

## 输出约束

- 主表联合主键：`trade_date + fund_code`。
- 明细表联合主键：`trade_date + fund_code + component_code`。
- `signal` 只能是 `arbitrage`、`watch`、`blocked`。
- `direction` 只能是 `create_sell_etf`、`buy_etf_redeem`、`hold`。
- `iopv_reconciliation_status` 只能是 `pass`、`failed`、`no_reference`、`not_self_calculated`。
