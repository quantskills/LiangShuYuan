# skill-strategy-gate

Result-type BUILD that runs a 3-state release gate (pass / reject / insufficient) on a trading strategy, detecting 6 defect types and writing a production parquet + HTML dashboard.

```powershell
cd 开发产物
python scripts/test.py
python scripts/build.py
python scripts/validate_build.py
```

```python
from scripts.gate import gate
verdict, findings = gate({...strategy metrics dict...})
print(verdict)  # pass / reject / insufficient
```

Frozen-baseline results: recall 10/10 (100%, incl. 4 edge defects), miss 0/4 (0%), false-positive 0/4 (0%), repair-recheck closed loop 6/6. Threshold sensitivity: see `开发产物/references/thresholds.md`; EVO platform run record: `python scripts/run_record.py`.

See `开发产物/references/quality_evidence.md` for per-defect evidence and the repair-recheck loop.
