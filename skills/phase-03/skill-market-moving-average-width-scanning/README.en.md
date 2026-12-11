# Market Moving-Average Width Scanning

This is a QuantSkills **Community Project** maintained by `WesleyWu2020`. It has
not been officially reviewed, certified, or approved by QuantSkills. It is not
an official, endorsed, or production-ready offering of QuantSkills, PandaData,
any exchange, or any index provider.

The project measures how many eligible Chinese equities trade above their
5/20/60/120-day simple moving averages, then combines breadth, index behavior,
cross-market structure, and causal peak evidence into auditable outputs. It is
for research and education only and is not investment advice.

## Supported use cases and boundaries

The five supported universes are all A-shares, CSI 300, CSI 500, ChiNext, and
STAR 50. Intended uses include breadth research, historical backfills,
cross-market comparisons, state classification, and offline artifact
validation.

This project is not a trade executor, return forecast, market-timing promise,
personalized investment service, or replacement for an official data source.
Breadth is descriptive; no state label implies future returns, safety, or a
trading recommendation.

## Data sources and assumptions

- Market data, calendars, security status, index membership, and index closes
  come from the configured PandaData gateway. PandaData does not endorse this
  project.
- Security prices use forward adjustment (`qfq`). This reduces artificial
  moving-average crossings caused by corporate-action gaps, but later corporate
  actions can retroactively revise historical qfq series. Publications therefore
  identify their data revision with `data_version`.
- All-A membership applies listing-age, suspension, risk-warning, and active-date
  checks. Index universes use the latest historical weight snapshot on or before
  the analysis date; future membership snapshots are never used for backfills.
- The analysis date must be a completed trading date. The default backfill is
  the three-year period ending on the latest completed trading date.
- Gateway credentials are supplied only through the deployment process
  environment and must never appear in commands, configuration, logs, or output.

Users are responsible for access rights, licenses, and terms governing third-party
data. This repository contains no private dataset.

## Install

```bash
cd market-moving-average-width-scanning
python -m pip install -e .
```

The default configuration is `config/defaults.yml`.

## Usage

```bash
python scripts/scan.py daily --config config/defaults.yml --output-dir output
python scripts/scan.py backfill --start-date 2023-08-13 --end-date 2026-08-11 --output-dir output
python scripts/validate.py --offline --config-only --config config/defaults.yml
python scripts/validate.py --online --config config/defaults.yml
```

`daily` scans one completed trading date; `backfill` scans a date range;
`validate --offline --config-only` checks configuration without reading
production artifacts; `validate --offline --output PATH` validates a specified
publication directory; and `validate --online` checks configuration and calendar
access. Output modes are `all`, `json`, `markdown`, `parquet`, and `manifest`.

## Default parameters

- Moving averages: 5, 20, 60, and 120 trading days
- Historical percentile: the 250 observations strictly preceding the current row
- Change windows: 5 and 20 trading days
- Minimum listing age: 60 trading days
- Coverage gates: block below 0.90; warn from 0.90 to below 0.95
- State percentiles: 0.10 low and 0.90 high; two-day confirmation
- Arrangement tolerance: 1%; peak lookback: 20 days; minimum peak drop: 5%

See [`market-moving-average-width-scanning/SKILL.md`](market-moving-average-width-scanning/SKILL.md)
for complete formulas, state rules, and data contracts.

## Artifacts and validation

Publications include latest-state and quality JSON, a Markdown report, and six
Parquet histories: `universe_membership`, `breadth`, `derived_indicators`,
`market_states`, `index_comparison`, and `pairwise_spreads`. `MANIFEST.json`
records the data date, rule/data revisions, validation status, and SHA-256 of
each published file.

Publication gates cover schemas, primary keys, dates, causality, coverage,
Parquet round-trips, report completeness, and manifest hashes. Low coverage,
future membership snapshots, invalid prices, duplicate keys, or failed
validation block a valid publication.

## Known limitations and risks

Results may be affected by source outages or revisions, historical membership
quality, suspension and risk-warning filters, limited IPO history, missing
long-window data, survivorship bias, and retroactive revisions to qfq history.
Historical validation does not guarantee future performance, and classification
does not eliminate model, data, liquidity, or extreme-market risk.

Every use of a published result must identify its artifact data date and state:
**Research and education only; not investment advice.**

## Project and license

- Upstream organization: [QuantSkills](https://github.com/quantskills)
- Upstream repository: [skill-market-moving-average-width-scanning](https://github.com/quantskills/skill-market-moving-average-width-scanning)
- Maintainer: `WesleyWu2020`
- License: GPL-3.0-only; see [LICENSE](LICENSE)
