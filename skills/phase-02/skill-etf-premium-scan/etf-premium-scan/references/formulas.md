# ETF 折溢价与成本公式

## IOPV

对每只 ETF 的最小申赎单位：

```text
component_value_i =
  cash_substitute_amount_i                         如果成分券必须现金替代且替代金额存在
  quantity_i * valuation_price_i                   否则

basket_value = sum(component_value_i)
adjusted_cash_component =
  cash_component                                      默认口径：现金差额未包含现金替代金额
  cash_component - cash_substitution_amount           若已确认现金差额包含现金替代金额

iopv = (basket_value + adjusted_cash_component) / creation_unit
premium_pct = etf_close / iopv - 1
premium_bp = premium_pct * 10000
```

现金项严禁双计。若 `cash_component` 已经包含全部现金替代差额，不得再把同一成分券的替代金额重复加到 `basket_value`。在接口口径未确认时，`cash_component != 0` 且存在实际现金替代金额的样本必须输出 `cash_component_overlap_risk`，默认不得给出套利信号。

## IOPV 复核

```text
cr_implied_iopv = creation_unit_value / creation_unit
iopv_rel_diff = abs(iopv / cr_implied_iopv - 1)
```

当 `creation_unit_value` 和 `creation_unit` 均有效时，自算 IOPV 必须与 `cr_implied_iopv` 做 reconciliation。默认阈值：

```text
iopv_reconciliation_threshold = 0.05
```

`iopv_rel_diff > threshold` 时，`iopv_reconciliation_status = failed`，该 ETF 必须 `blocked`，不得输出 `arbitrage`。

## 历史 z-score

```text
premium_zscore =
  (premium_bp_t - mean(premium_bp_{t-lookback:t-1}))
  / std(premium_bp_{t-lookback:t-1})
```

只允许使用 `trade_date` 之前的历史数据。默认参数：

```text
lookback_days = 120
min_history_days = 60
z_threshold = 2.0
cross_border_z_threshold = 2.5
```

## 可套利净边际

```text
raw_edge_bp = abs(premium_bp)

net_edge_bp =
  raw_edge_bp
  - settlement_cost_bp
  - quota_penalty_bp
  - tax_fee_bp
  - impact_cost_bp
```

其中：

```text
settlement_cost_bp = settlement_days * funding_rate_bp_per_day
impact_cost_bp = etf_leg_cost_bp + basket_leg_cost_bp + cash_substitution_cost_bp + fx_cost_bp
```

## 信号门槛

```text
signal = arbitrage 当且仅当：
  iopv_reconciliation_status != failed
  cash_component_overlap_risk 未被阻断
  abs(premium_zscore) >= z_threshold_used
  net_edge_bp > min_net_edge_bp
  cash_substitution_ratio <= 0.05
  direction 对应的申购/赎回状态可用
  没有缺失成分估值价
```

方向：

```text
premium_bp > 0  -> create_sell_etf
premium_bp < 0  -> buy_etf_redeem
premium_bp == 0 -> hold
```
