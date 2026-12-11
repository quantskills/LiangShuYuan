# LHB Seat Classifier + Strategy Backtest

Identifies whether a dragon-tiger list seat is an **institution** or a **famous hot-money (游资)**,
aggregates institution/hot-money/northbound/quant net flows, and backtests whether seat nature
predicts future returns. Data source: PandaData.

## Capabilities

1. **Seat identification** — maps broker seat names to 机构/北向/著名游资/量化/普通,
   with famous hot-money tagged by **identity** (章盟主/炒股养家/佛山系/宁波桑田路…) and tier S/A/B.
2. **Net-flow aggregation** — per stock per day, institution/hot-money/northbound/quant net buy.
3. **Strategy backtest** — future T+1/5/10/20 returns by group, excess vs market, IC
   (pure pandas/numpy, no scipy).

## Quick start

```powershell
$env:PANDA_DATA_USERNAME="..."
$env:PANDA_DATA_PASSWORD="..."
cd 开发产物
python scripts/test.py
python scripts/run_production.py --start 20260501 --end 20260914
```

## Outputs

- `生产产物/database.parquet` — seat classification results
- `生产产物/sample_dashboard.html` — institution/hot-money net-buy board
- `生产产物/回测报告.html` — strategy backtest report

## Disclaimer

Community Project, not audited/endorsed by QuantSkills. Seat identity is based on publicly
circulated hot-money seat lists, which change over time and must be verified continuously.
Research/education only, not investment advice.
