# skill-announcement-scoring

Signal-type BUILD that scores A-share announcements as bullish/bearish (rule engine + LLM) and writes a production parquet + HTML dashboard.

```powershell
cd 开发产物
python scripts/test.py
python scripts/build.py
python scripts/validate_build.py
```

```python
from scripts.rule_score import score_title
score, direction, reason = score_title("关于终止发行股份购买资产...的公告")
```

See `开发产物/references/quality_evidence.md` for the 142-announcement real-data scoring evidence.
