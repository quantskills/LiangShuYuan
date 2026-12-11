# skill-strategy-scoring

Result-type BUILD that scores a trading strategy on a six-dimension card and writes a production parquet + HTML dashboard.

```powershell
cd 开发产物
python scripts/test.py
python scripts/build.py
python scripts/validate_build.py
```

```python
from scripts.strategy_score import score_strategy, format_report
res = score_strategy({...metrics dict...})
print(format_report(res))
```

See `开发产物/references/quality_evidence.md` for counterexample / gradient / boundary test evidence.
