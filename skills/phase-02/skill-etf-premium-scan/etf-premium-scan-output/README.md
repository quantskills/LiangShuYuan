# ETF 折溢价扫描输出样本

本目录为轻量审计样本，不包含完整生产数据。

## 保留文件

| 文件 | 说明 |
|---|---|
| `etf_premium_scan.parquet` | 主结果小样本，保留 20 个交易日，每个交易日每类 `signal` 最多 25 条 |

## 样本范围

- 日期范围：2026-06-17 至 2026-07-17
- 行数：1500
- 信号分布：`arbitrage=500`，`watch=500`，`blocked=500`
- 字段：与完整主结果表保持一致，包含 IOPV 复核、现金项重叠防护和 z-score 历史来源字段

## 只读验收

```bash
cd ETF/etf-premium-scan
python scripts/validate_light_package.py
```

该验收只读取轻量包内的 `SKILL.md` 与主结果样本，用于检查路径、字段、主键、`iopv_reconciliation_status`、`cash_component_overlap_blocked`、`premium_zscore` 和 `signal` 的一致性。

## 外置数据

为控制交付体积，以下完整生产文件未放入本目录：

- `etf_constituent_risk.parquet`
- `parts/scan_*.parquet`
- `parts/detail_*.parquet`
- 完整 `dashboard.html`

需要复现实盘级生产结果时，应使用开发 skill 重新生成或从外部生产存储读取完整 parquet。
