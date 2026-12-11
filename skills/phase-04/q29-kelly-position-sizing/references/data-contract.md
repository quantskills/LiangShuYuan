# 数据契约与可复现记录

## 1. 输入数据（真实数据模式必需）

### signals.csv

必需列：`signal_id`, `generated_at_utc`, `direction`, `planned_entry_at_utc`, `exit_at_utc`。
将 `entry_rule_id`, `exit_rule_id`, `stop_rule_id`, `strategy_version`, `symbol`, `contract_type` 作为信号追溯字段，或在配套规则和配置中登记。收集输入及缺项提问见 [输入清单](intake.md)。

- `direction` 只允许 `-1, 0, +1`。
- 信号须能重演；为策略、规则、配置和文件内容分别保存哈希。
- 对于已在未来决定的平仓事件，不得将未来平仓价或收益作为当前下单的输入。退出事件应通过冻结规则与历史行情回放生成。

### market data

按交易所与合约实际时间戳提供：成交参考价或成交/盘口行情（或有说明的保守撮合近似）、标记价格、合约乘数、订单过滤器、资金费时间与费率、手续费层级、历史初始/维持保证金档位、杠杆上限、数量步长、最小数量/名义额。必须标记历史数据来源和规则生效区间。

### account_config / split_config

字段包括：`initial_equity`, `currency`, `exchange`, `symbol`, `contract_type`, `margin_mode`, `leverage_cap`, `margin_buffer`, `train_start/end`, `validation_start/end`, `test_start/end`, `rebalance_schedule`, `seed`, `timezone=UTC`。

另需显式登记以下四组口径字段（缺失即视为 `PARTIAL`，不得默认填充）：

- **成本**：`fee_per_leg`（单边费率）、`fee_basis`、`slippage_bps`（必填数字）、`slippage_basis`（取 `actual_fill` 时 `c_slip` 必须为 0）、`funding_sign`（正费率多头付费或空头付费）。
- **门控**：`gate.external_risk_budget.enabled`，以及 `r / d / c / g` 的取值；该预算启用时必须标注为**外部约束**，不得作为模型默认上限。
- **破产上限**：`ruin_cap.kappa` 与 `ruin_cap.x_stress`，用于 `h_ruin = kappa/|x_stress|`。
- **可比性**：`vol_return_basis`（`time_weighted` 或 `per_trade`）、`kelly_distribution`（`binned` 默认，K/FK/DRK 同分布；`raw` 仅诊断）、`exposure_matching`（目标模型、匹配模型、仅在验证期拟合）、`kl_binning.bins`。`delta`/`gamma` 必须登记为单一选定值；`select_hyperparams=true` 时由验证期候选回放产生，不得到测试期再调。

对固定信号的可复现性要求：一个交易触发条件不能在验证或测试阶段根据表现被修改。

## 2. 输出记录字段

### trades.csv

`model,signal_id,signal_time,side,equity_before,h_theoretical,h_after_shrink,h_after_gate,h_executed,qty_requested,qty_filled,entry_time,entry_price,exit_time,exit_price,gross_pnl,fees,slippage_cost,funding_net,net_pnl,liquidated,bankrupt,liquidation_shortfall,skip_reason,gate_reason,margin_initial,margin_maintenance,params_snapshot_id`

含失败或跳过的信号行，即使 `qty_filled=0`；若产生多笔成交，另输出 fills 或 events 明细记录以支持审计。

`gate_reason` 的取值必须能区分**哪一层**截断了仓位，至少包含：
`ok / leverage_cap / initial_margin / mark_stress / aggregate_cap /
external_risk_budget / min_qty / min_notional / no_cash`。
`aggregate_cap` 出现即说明并发持仓触顶，必须同时给出未触顶子样本的对照。

`slippage_cost` 在使用实际成交价记账时填 `NaN` 并在报告中说明"已含在成交价内"，
填 0 会被误读为"无滑点"，填正数则是重复计费。

### equity_curve.csv

`model,timestamp_utc,equity,account_balance,unrealized_pnl,available_margin,initial_margin,maintenance_margin,mark_price,position_qty,peak_equity,drawdown,liquidation_flag,event_type`

时间序列频率和标记价格取样规则必须统一；有现金流出入需单独记录，收益指标要剔除外部资金流影响。

### delta_curve.csv

`delta,h_drk` 二列，外加同名 `.meta.json`：`delta_crit`、`h_kelly`、
`inner_width`、`calibration_ref`、`robust_per_doc_criterion`。

这是 SKILL.md §5 要求交付项的落地格式。`h_drk` 必须单调不增，且
`delta=0` 端点等于 `h_K`——两点都由测试锁定，报告层不得只贴单点。

### edge_test（写入 metrics.csv 同目录的 summary 或 conclusion.md）

`mean,t_stat,p_value,n,verdict`。`verdict ∈ {edge_detected, no_edge, insufficient}`。

这是仓位研究的前置门槛：先用区块 bootstrap 检验 `H0: E[x] <= 0`。
若未通过，任何正仓位都是在给噪声加杠杆，DRK 只是把错误赌注下小一点。

### metrics.csv

`model,variant,split,annual_log_growth,cagr,mdd,drawdown_duration,tail_cvar,liquidation_count,avg_effective_leverage,avg_margin_utilization,total_fees,total_funding,total_slippage,turnover,trade_execution_rate,gate_binding_rate,zero_position_rate,h_ratio_vs_k,h_exec_ratio_vs_k,mean_h,mean_risk,n_trades,delta_vs_fr,delta_vs_vol,bootstrap_ci_low,bootstrap_ci_high,status`

其中 `h_ratio_vs_k` / `h_exec_ratio_vs_k` 必须用**同一 variant/split 的 K** 作分母，用于读出每个模型等价于多少倍 Kelly（DRK 与 FK 的归因必须依赖该列；未提供则只能比较杠杆水平）。

补充列（参考实现已输出）：

- `variant ∈ {raw, matched}`：`matched` 为等风险匹配后（验证期拟合、测试期冻结），
  `raw` 只用于展示"不同杠杆水平下的差异"，**不得**用于 H1/H4 判定。
  匹配后必须核验 `|mean_risk_m − mean_risk_DRK| / mean_risk_DRK <= 5%`；
  超过 5% 或 scale 被 cap 截断时标 `mismatch`/`clipped`，不得写"已匹配"。
- `mean_h`、`mean_risk = mean(abs(h_executed) · σ_train)，共同信号包含拒单和零仓`：匹配前后的实际敞口与事前风险，
  是判断"匹配是否成功"的直接证据。
- `n_trades`：测试段成交笔数。低于 30 时结论一律降级为"数据不足"。

### io_index.json

可机器校验的输入输出台账，取代"只有字段说明、没有实际文件"的做法。

```json
{
  "generated_at_utc": "...", "command": "...", "python": "3.12.3",
  "numpy": "1.26.4", "pandas": "3.0.3",
  "data_label": "REAL_MARKET", "mode": "real",
  "inputs":  [{"kind":"input","path":"...","bytes":0,"sha256":"...","mtime_utc":"..."}],
  "outputs": [{"kind":"output","path":"...","bytes":0,"sha256":"...","mtime_utc":"..."}],
  "artifacts_required": ["research_protocol.md", "..."]
}
```

判定"可复跑"的最低标准：同一 `inputs` 哈希集合重跑，数值产物（trades/equity/metrics/delta/robustness）哈希集合不变；`io_index.json`/`run.log` 含运行时间戳，不参与逐位比较。

### baseline_lock.json / comparison_lock.json

基线锁保存独立的 FR/VOL raw、训练快照、数据和代码 SHA-256、时间窗口、账户政策和期末指标。
`--freeze-baseline` 建立基线锁。重跑自动核验，漂移时拒绝覆盖。候选 δ/γ 和验证期拟合的比例保存在对照锁。

### 账本与评估窗口

`trades.csv` 和 `equity_curve.csv` 的 `split` 字段区分验证与测试。两个阶段各自从空仓开始。
期末未退出的仓位标记 `open_at_end`，按市值计算净损益，不产生虚拟平仓手续费。
`events.csv` 记录钱包变动，保证金预留单列。全仓资产耗尽时保留经济损失及穿仓缺口，
显示权益归零的差额另记 `equity_floor`，成对增长区间标记不可估。
回放采用线性 PnL、固定费率和保证金档位。逐仓盘中成交价和全仓收盘标记价是可核验范围有限的代理。

## 3. 完整性审计

- 检查时点与时区、重复信号 ID、行情缺口、负数费用/资金费符号约定与单位换算。
- 只允许用历史已知数据计算交易决策时估计变量，按退出完成时点进入训练集合；
  测试期从**训练期末**冻结（`freeze_at`），测试期已结算交易不回流估计器。
- 若标记价路径、资金费、维持保证金资料缺失，必须在 data_audit.md 中指出无法完成强平验证的具体区间。
- 同一信号在不同模型中可能未成交：记录其 `skip_reason`，不要从分母中悄悄删除。
- 保留数据来源、脚本版本、依赖版本和随机种子，保证独立复现实验。

### 按手手续费与零成交量

`costs.fee_basis: contract` 时，`fee_per_leg` 是每手、每边的账户币种金额。按名义额计费仍用 `notional`。当前两边使用同一费率或金额。若行情附带 `volume`，零成交量入场保留信号并记拒单，同一信号不会进入收益分布。尚不能模拟零成交量退出或以 bar 成交量推断实际可成交手数。
