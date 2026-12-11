---
name: disclosure-calendar
description: A-share disclosure calendar and earnings-forecast consistency audit skill using Pandadata disclosure dates, fina forecast and performance.
license: MIT
metadata:
  organization: QuantSkills
  project_type: skill
  collection: disclosure-calendar
quantSkills:
  project_type: skill
  category: monitor
  tags: [a-share, disclosure, forecast, pandadata]
  platforms: [claude-code, codex, cursor]
  status: community-project
  requires: [skill-pandadata-api]
  summary_zh: "A股披露日历与预告一致性审计。"
  summary_en: "A-share disclosure calendar and forecast consistency audit."
---

# Disclosure Calendar

```python
from scripts.build import run
out = run({"start_date": "20250101", "end_date": "20250630"})
```

Interfaces: `get_stock_disclosure_date`, `get_fina_forecast`, `get_fina_performance`.
