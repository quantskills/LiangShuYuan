---
name: etf-premium-scan
description: 当需要用 PandaAI data 基金接口开发、计算、验证 ETF 折溢价与可套利性横截面扫描时，使用此 skill。覆盖申赎清单、成分券、ETF 二级价格、自算 IOPV、现金替代/停牌风险、冲击成本、历史 z-score 阈值和生产 parquet 输出。
tags: [quant, etf, premium-discount, development]
---

# ETF 折溢价扫描

## 适用场景
- 计算单日 ETF 横截面折溢价。
- 判断折价/溢价是否具备真实套利空间。
- 输出成分停牌、现金替代、冲击成本、历史异常程度和阻断原因。

## 核心口径
- 裸折溢价不等于可套利。信号必须通过四层门槛：T+1 到账/资金占用、申赎限额、税费、冲击成本。
- 成分停牌视为必须现金替代；现金替代比例 `> 5%` 的 ETF 单列剔除。
- 跨境 ETF 单独标记，使用更严格的历史折溢价 z-score 阈值，并输出汇率/时差风险字段。
- 折溢价异常程度用每只 ETF 自身历史分布计算，不使用全市场统一均值。
- 自算 IOPV 必须与申赎清单隐含 IOPV 做 reconciliation；偏离超过阈值时不得给出套利信号。
- 若现金差额与现金替代金额可能重叠，默认阻断交易信号；确认接口口径后可通过配置扣除重叠金额。

## 输入接口
| 用途 | 接口 |
|---|---|
| 申赎清单 | `panda_data.get_fund_etf_cr` |
| 申赎成分券 | `panda_data.get_fund_etf_constituents` |
| ETF 二级价格 | `panda_data.get_fund_daily` |

接口字段口径见 [`references/data_guide.md`](references/data_guide.md)。本地 `panda_data` 对这些接口标注过“废弃或未上线”警告，正式运行前先执行 `scripts/probe_schema.py`。

## 输出结果
主结果表 `etf_premium_scan.parquet` 一行对应一个 `(trade_date, fund_code)`：

| 字段 | 说明 |
|---|---|
| `iopv` | 自算单份 ETF 理论价值 |
| `iopv_source` | `self_calculated_basket` / `cr_unit_nav` / `cr_creation_unit_value` |
| `cr_implied_iopv` | 申赎清单金额隐含的单份 IOPV |
| `iopv_rel_diff` | 自算 IOPV 与申赎清单隐含 IOPV 的相对偏离 |
| `iopv_reconciliation_status` | `pass` / `failed` / `no_reference` / `not_self_calculated` |
| `adjusted_cash_component` | 用于 IOPV 计算的现金差额 |
| `cash_component_overlap_risk` | 现金差额与现金替代金额可能重叠 |
| `premium_bp` | 裸折溢价，bp |
| `premium_zscore` | 该 ETF 历史折溢价 z-score |
| `premium_history_source` | z-score 历史折溢价来源 |
| `cash_substitution_ratio` | 现金替代金额 / 篮子价值 |
| `impact_cost_bp` | ETF leg + basket leg + 现金替代/停牌成本 |
| `net_edge_bp` | 扣四层门槛后的净边际 |
| `quota_status` | 申购/赎回方向额度状态 |
| `tradable` | 是否通过硬性可交易门槛 |
| `risk_level` | `low` / `medium` / `high` |
| `direction` | `create_sell_etf` / `buy_etf_redeem` / `hold` |
| `signal` | `arbitrage` / `watch` / `blocked` |
| `block_reason` | 阻断原因，分号分隔 |

成分风险表 `etf_constituent_risk.parquet` 一行对应一个 `(trade_date, fund_code, component_code)`。

轻量交付包中的 `../etf-premium-scan-output/etf_premium_scan.parquet` 是审计样本，不包含完整成分风险表和分日 parts。完整生产结果需通过 `run_recent.py` 或生产任务重新生成。

## 依赖
- 读取轻量交付包：`pandas`、`pyarrow`。
- 离线验证与仪表盘：同读取依赖，无需 `panda_data`。
- 重新拉取接口或生成完整生产结果：先安装 `requirements-dev.txt`，并额外安装内部 PandaAI data SDK（提供 `panda_data` 模块），再配置仓库根目录 `.env` 中的 `PANDA_DATA_USERNAME` / `PANDA_DATA_PASSWORD`。

## 使用方式
```bash
cd ETF/etf-premium-scan

# 探测接口字段
python scripts/probe_schema.py --date 20260528 --symbol 510300.SH

# 单日扫描
python scripts/scan.py --date 20260528 --symbol 510300.SH

# 离线合成数据验证
python scripts/validate.py

# 轻量交付包只读验收，不拉接口、不重算 IOPV
python scripts/validate_light_package.py

# 对已落地扫描结果做历史评估
python scripts/backtest.py --scan-parquet ../etf-premium-scan-output/etf_premium_scan.parquet

# 为已落地结果补充 IOPV/现金项硬防护字段
python scripts/harden_scan_output.py --output-dir ../etf-premium-scan-output

# 跑最近 20 个真实交易日并写入生产目录
python scripts/run_recent.py --recent 20 --start-date 20260101
```

重新拉取接口前，需先在仓库根目录 `.env` 配置：
```text
PANDA_DATA_USERNAME=...
PANDA_DATA_PASSWORD=...
```

## 验收要求
- 不允许未来函数：z-score 只使用当前交易日前的历史折溢价。
- 不允许现金项双计。
- 自算 IOPV 与申赎清单隐含 IOPV 偏离超过阈值时必须 `blocked`。
- 现金差额与现金替代金额可能重叠且未确认口径时必须 `blocked`。
- 现金替代比例 `> 5%` 必须 `blocked`。
- 缺少成分券估值价/替代金额时不得静默填 0。
- 跨境 ETF 必须单独标记，不得和境内宽基 ETF 用同一信号阈值。
- 不通过 `validate.py` 不得进入生产。
- 轻量交付包不通过 `validate_light_package.py` 不得交付审计。
