# Manual validation workflow

Use `tests/fixtures/manual_sample_template.csv` as the review worksheet. Keep at
least 20 distinct trading dates (weekends are rejected), fill the `expected_*` columns from an independent
calculation, and compare them with the generated `actual_*` columns.

Each logical row is unique by `(date, universe, ma_window)`. Both expected and
actual counts must satisfy `above_ma_count <= calculable_count <= eligible_count`.

Run:

```bash
python market-moving-average-width-scanning/scripts/validate.py --manual-sample PATH
```

The checker writes the `matched` column using exact agreement across all three
count fields, rewrites the CSV, and requires at least 95% exact-row agreement.
Successful validation updates the manual-agreement section of
`market-moving-average-width-scanning-production/validation/ANALYSIS_REPORT.md`.

The offline gate updates the same report and creates
`market-moving-average-width-scanning-production/.validation/offline.pass` only
after every offline check passes. Its causal check samples production output and
rejects a sample with zero evidence records.

For this repository's manifest-only state, run the safe configuration-only gate:

```bash
python market-moving-average-width-scanning/scripts/validate.py --offline \
  --config-only --config market-moving-average-width-scanning/config/defaults.yml
```

Use `--offline --output PATH` only when a separately authorized publication
contains validated result artifacts; causal checks never fall back to test data.

The online smoke test is opt-in:

```bash
RUN_PANDA_ONLINE=1 python -m pytest market-moving-average-width-scanning/tests/integration/test_panda_online.py -v
```

Credentials must be supplied through `PANDA_DATA_USERNAME` and
`PANDA_DATA_PASSWORD` in the process environment or a secret manager. Never
place credential values in this worksheet, reports, logs, or repository files.
