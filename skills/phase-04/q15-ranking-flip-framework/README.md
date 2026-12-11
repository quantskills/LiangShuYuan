# 通用策略研究排名翻转工作体系 1.0.0

**交付主体是框架，不是 IF2506 或某个策略的测算。** 任意股票、期货、基金、组合或其他策略研究，只要先由原研究系统输出**同频、同风险预算、可按日期和策略逐期配对的收益结果**，即可按此契约比较“旧研究口径”和“统一新口径”，得到可追溯的排名翻转或稳定判定。框架不从价格生成交易、不重建回测引擎、不替策略优化参数，也不依赖 QuantStudio、数据账户、网络或第三方 Python 包。需要 Python **3.10+**，解压目录及指定的输出目录须可写。

## 三条命令

在 ZIP 解压根目录：

```sh
python run_examples.py
python rankflip.py --config examples/flip/config.json --daily examples/flip/daily.csv --out examples/flip/results
python verify.py --config examples/flip/config.json --daily examples/flip/daily.csv --out examples/flip/results
```

第一条是一键**体系验收**：13 项单元/拒绝测试，真实执行合成翻转样例与合成稳定样例，再验证不可比输入确实拒绝；结果写入 `acceptance.json`。第二条展示**任一研究数据**的单研究入口；它在生成后立即调用独立验证器。第三条可在另一时间/机器**只读复查同一输入与输出**。把 `--config` 和 `--daily` 换成你自己事先冻结的输入，`--out` 用新的空目录。退出码非零代表失败，不能继续引用旧输出。Windows 可用 `py -3.13` 替换 `python`。

## 工作体系及适用条件

1. **冻结研究样本和快照**：逐策略登记真实策略 ID、合法数据快照、适用资产/宇宙、原始回测导出/日志 ID、旧新口径定义、研究截止及测试日期、主排序指标与同分带；另保存第三方原始导出证据。`evidence_ref` 是你填入的引用字段，代码只检查非空，**不对真实性背书**。
2. **归一化旧/新逐期结果**：每行一个 `(date,strategy_id,scenario_id)`，数值为同口径周期收益率 `period_return`。可附加相同货币单位的 `gross_pnl,fee,net_pnl` 三列以获得逐日净损益桥接；不带三列也能比较收益率。对每个策略和情景提供相同冻结测试日，或显式启用有覆盖门槛的共同交集。导出适配器由原研究方负责，不能凭新口径推造不存在的旧账。
3. **可比性闸门**：强制所有情景的 `data_snapshot,universe,sample_split,return_basis,frequency,risk_budget,currency,calendar,position_rule` 一致；默认仅允许 `execution,cost` 差异；还可通过 `declared_changes` 显式声明换月映射、资金成本、风控、现金处理、估值或训练政策等预先定义的差异轴；全部策略必须在所有情景出现；日期、非有限值、重复键、费用勾稽和不足的重合样本均拒绝。配置不一样但经济口径实为同一，需要先清晰统一元数据；字符串相同**不能证明**实际上相同。
4. **成对比较与归因**：对每个策略、同一测试日列出旧收益、新收益、差额与可选净损益差；计算所有情景的 Sharpe、累计收益、年化收益、最大回撤、主指标名次/间距，Top-K 重合、原始名次变化。只有执行/费用两轴变化时，可选且只能同时提供 `execution_only`（新执行+旧费用）和 `cost_only`（旧执行+新费用）构成 2×2；其他轴变化须分研究批次逐次比较，不能误用本桥接，输出两个替换顺序的主指标桥接及交互项；桥接为**口径路径的算术恒等式，非因果估计**。
5. **判断与证据边界**：`descriptive_class=flip/stable/borderline`；如果旧或新排序有任何相邻差 ≤ 预注册的 `tie_band`，即为 `borderline`。`raw_rank_flips` 仍展示机械变化；同分按策略 ID 排序，不能借此断言真实优劣。`statistical_significance=not_evaluated`：无 HAC、PBO、DSR 等统计检验，最多作描述性排序，不声称可交易优势或任何研究普适性。
6. **版本、独立复核、发布**：每个研究输出 `manifest.json` 记录输入、生成/审计脚本及各输出 SHA-256、Python 版本和来源引用；`verify.py` 不导入排名引擎，从冻结逐期输入重新计算指标、排名、配对账、2×2 以及文件指纹。保存 config、CSV、结果及原始来源凭证；另一个人用同样三参数执行验证。修改数据/指标/口径须创建新研究版本，不覆盖既有发布，便于回滚。

## 输入契约（rankflip-1）

最容易上手的方法是复制 `examples/flip/config.json`，改 `study_id,claim_scope,strategies,scenarios,test_start,test_end,primary_metric,periods_per_year,top_k,tie_band`，并用自己的标准化 `daily.csv` 替换样例。不得改样例后继续沿用其演示证据引用。

| 属性 | 合同 |
|---|---|
| 配置 `scenarios` | **必需** `old` 与 `new`；可选成对 `execution_only` 与 `cost_only`。每个情景写上述 9 个相等口径字段、必填 `execution,cost` 和非空 `evidence_ref`。默认 `declared_changes=["execution","cost"]`；可声明可选轴 `contract_mapping,funding,risk_control,cash_treatment,valuation,training_policy`，若选用须每个情景都有该字段；未声明的旧新差异或无差异均拒绝。 |
| 逐期 CSV | 仅四个必需列 `date,strategy_id,scenario_id,period_return`；可选三列 `gross_pnl,fee,net_pnl` 必须**全有或全无**，且 `gross_pnl-fee≈net_pnl`（0.011 绝对货币容差）。CSV 第一行字段名，UTF-8，日期 `YYYY-MM-DD`，收益用小数：1% 写 `0.01`，收益 >−100%，不得缺失/重复/非有限。 |
| 日期配对 | 默认 `pairing_policy=strict_equal`，所有策略×情景测试日期**完全相同**；`intersection` 需显式设置 `min_overlap_ratio`（公共日期数/并集日期数），丢弃日期列在 `coverage.json`。共用测试日数须≥`min_periods`（≥3）。`test_start/test_end` 为包含端点的预先冻结测试窗；窗外训练记录不参与排名。 |
| 排名指标 | `primary_metric` 可为 `sharpe`、`cumulative_return`、`annualized_return`、`max_drawdown`，全部**数值降序**；`max_drawdown` 为非正值，越接近 0 越好。Sharpe=逐期收益均值/样本标准差×√`periods_per_year`，零均值/零方差记 0，非零常数收益拒绝；年化收益 `(∏(1+r))^(periods_per_year/n)-1`，累计收益 `∏(1+r)-1`，回撤是相对历史权益峰值的最小变化。 |
| 容差与判断 | `tie_band`≥0 仅在主指标原单位上划定**描述性邻位带**，绝非显著性区间；名次 1..N，精确指标相等时按 ID 升序；主指标变化、Top-K 与原始名次变化均直接重算。 |
| 费用/成交 | 本框架只接收你提供的**已经建模扣费**逐期收益。没有行情、订单与成交明细，无法从结果倒推真实执行、价差、市场冲击、保证金、换月、容量或是否前视。不同资产适配时由上游统一币种、年化因子、收益/风险预算、市场日历与费率。 |

**原始证据最低约束**：实际研究应保存组织授权的策略及快照、源系统旧新结果原件和成交/费用假设；若旧数据缺失或横向快照/标的、信号定义不一致，应标记“不可比”，不得填合成值混作真实历史。自带 `examples/flip`、`examples/stable` 完全是可重复的**合成验收夹具**；`examples/incomparable` 刻意混合不同宇宙，必须报错。它们验证框架功能，**不等于真实策略的排名发生了翻转**。

## 输出索引

- `summary.csv`：逐策略逐情景指标/可选损益；`rankings.csv`：主指标数值、名次与邻位差；`comparison.csv`：旧新逐策略名次/指标/损益差；`paired_daily.csv`：逐日配对原值/差值；`decision.json`：描述性结论、Top-K、未经检验的显著性状态；`coverage.json`：日历重合/丢弃说明。
- 可选 `effects.csv`：执行先行、费用先行两种路径及交互，前提是真实有四角口径输出；没有四角时**不能把旧新差分拆为两个独立因果效果**。
- `manifest.json`：输入/代码/输出指纹；`acceptance.json` 只针对 ZIP 内合成验收样例。`make_fixtures.py` 可确定性重建样例 CSV；`package_release.py` 对发布 ZIP 逐文件核对并生成外置 SHA-256 文本。

研究风险详见 `METHOD.md`。本报告基于公开数据与规则化分析生成，仅供研究参考，不构成任何投资建议。
