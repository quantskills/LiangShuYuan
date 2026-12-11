---
name: etf-premium-scan-production
description: 当需要读取 ETF 折溢价与可套利性扫描的生产结果或轻量审计样本时，使用此 skill。该 skill 只读取已生成的 Parquet 结果，不在调用时重新拉取接口或重新计算 IOPV。
tags: [quant, etf, premium-discount, production]
---

# ETF 折溢价扫描生产结果样本

## 结果文件
- 主结果样本：`etf-premium-scan-output/etf_premium_scan.parquet`（相对本 `SKILL.md` 所在目录）
- 样本说明：`etf-premium-scan-output/README.md`
- 完整成分风险与分日 parts 未随轻量包内置，需从外部生产存储读取或用开发 skill 重新生成。
- 完整生产更新频率：每日收盘后
- 生成方式：由开发 skill `etf-premium-scan` 的 `scripts/export_production.py` 生成

## 主结果字段
| 字段 | 说明 |
|---|---|
| `trade_date` | 交易日期 |
| `fund_code` | ETF 代码 |
| `iopv` | 自算单份 ETF 理论价值 |
| `iopv_source` | IOPV 来源；非 `self_calculated_basket` 时不得直接交易 |
| `cr_implied_iopv` | 申赎清单金额隐含的单份 IOPV |
| `iopv_rel_diff` | 自算 IOPV 与申赎清单隐含 IOPV 的相对偏离 |
| `iopv_reconciliation_status` | `pass` / `failed` / `no_reference` / `not_self_calculated` |
| `adjusted_cash_component` | 用于 IOPV 计算的现金差额；必要时扣除已在现金替代中计入的金额 |
| `cash_component_overlap_risk` | 现金差额与现金替代金额可能重叠 |
| `premium_bp` | 裸折溢价，bp |
| `premium_zscore` | 历史折溢价 z-score |
| `premium_history_source` | z-score 历史折溢价来源 |
| `cash_substitution_ratio` | 现金替代比例 |
| `impact_cost_bp` | 冲击成本 |
| `net_edge_bp` | 扣成本后的净边际 |
| `quota_status` | 申购/赎回方向额度状态 |
| `tradable` | 是否通过硬性可交易门槛 |
| `risk_level` | 风险等级 |
| `direction` | 套利方向 |
| `signal` | `arbitrage` / `watch` / `blocked` |
| `block_reason` | 阻断原因 |

## 读取规则
```python
import pandas as pd
from pathlib import Path

skill_root = Path("ETF")  # 若当前目录已经是 ETF，可改为 Path(".")
df = pd.read_parquet(skill_root / "etf-premium-scan-output" / "etf_premium_scan.parquet")
latest = df["trade_date"].max()
signals = df[(df["trade_date"] == latest) & (df["signal"] == "arbitrage")]
```

## 轻量包验收
```bash
cd ETF/etf-premium-scan
python scripts/validate_light_package.py
```

该验收只读取 `ETF/SKILL.md` 和 `ETF/etf-premium-scan-output/etf_premium_scan.parquet`，用于确认相对路径、字段契约、主键、IOPV 复核阻断、现金项重叠阻断和 z-score 门槛，不拉取接口、不重新计算 IOPV。

## 禁止行为
- 不允许在 agent 调用时重新拉取 `panda_data` 原始接口。
- 不允许在 agent 调用时重新计算 IOPV。
- 不允许忽略 `block_reason` 直接按裸 `premium_bp` 排序交易。
- 不允许忽略 `iopv_reconciliation_status == "failed"` 的结果。
- 不允许忽略 `cash_component_overlap_risk` 直接交易。
- 不允许把跨境 ETF 与境内 ETF 用同一裸折溢价阈值比较。

## 关联资源
- 开发 skill：[`etf-premium-scan`](../etf-premium-scan/SKILL.md)
- 数据口径：[`references/data_guide.md`](../etf-premium-scan/references/data_guide.md)
