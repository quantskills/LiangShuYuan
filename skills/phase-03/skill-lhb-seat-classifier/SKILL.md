---
name: lhb-seat-classifier
description: LHB seat nature classifier skill. Identifies whether a dragon-tiger list seat is an institution or a famous hot-money (游资), aggregates institution/hot-money/northbound/quant net flows, and backtests whether seat nature predicts future returns.
license: MIT
metadata:
  organization: QuantSkills
  project_type: skill
  collection: dragon-tiger
quantSkills:
  project_type: skill
  category: signal-analysis
  tags: [a-share, dragon-tiger, seat, hotmoney, strategy, pandadata]
  platforms: [claude-code, codex, cursor]
  status: community-project
  requires: [skill-pandadata-api]
  summary_zh: "龙虎榜席位性质识别（机构vs著名游资）+ 策略回测，落地 parquet + HTML + 回测报告。"
  summary_en: "Dragon-tiger seat nature classifier (institution vs famous hot-money) with strategy backtest."
---

# LHB Seat Classifier

## Auth

```powershell
$env:PANDA_DATA_USERNAME="..."
$env:PANDA_DATA_PASSWORD="..."
```

## Entry

```python
from scripts.build import run
out = run(None, config={"start_date": "20260914", "end_date": "20260914"})
```

## Data note

Uses `get_lhb_detail` (seat-level), `get_lhb_list`, `get_stock_daily` from PandaData.
Full-market cross-month pulls must be split by month to avoid `IncompleteRead`.
