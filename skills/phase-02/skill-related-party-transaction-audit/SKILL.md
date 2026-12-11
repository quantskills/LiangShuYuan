---
name: related-party-transaction-audit
description: A-share related-party transaction audit using Pandadata get_stock_rela_party_trans, with amount/control risk grading and production parquet output.
license: MIT
metadata:
  organization: QuantSkills
  project_type: skill
  collection: related-party-transaction-audit
quantSkills:
  project_type: skill
  category: monitor
  tags: [a-share, related-party, corporate-action, pandadata]
  platforms: [claude-code, codex, cursor]
  status: community-project
  requires: [skill-pandadata-api]
  summary_zh: "A股关联交易审计：正式接口 get_stock_rela_party_trans + 金额/控制关系风险分级。"
  summary_en: "A-share related-party audit via get_stock_rela_party_trans."
---

# Related Party Transaction Audit

## Auth

```powershell
$env:PANDA_DATA_USERNAME="..."
$env:PANDA_DATA_PASSWORD="..."
```

## Entry

```python
from scripts.build import run
out = run({"start_date": "20240101", "end_date": "20250630"})
```

## Data note

**Formal API:** `get_stock_rela_party_trans`  
Source `amount` unit is **10,000 CNY (万元)**. Do not fall back to material contracts.
