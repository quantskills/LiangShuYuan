---
name: skill-market-moving-average-width-scanning
description: Research-only market breadth scanning across five Chinese equity universes using moving-average participation, causal indicators, and validated artifacts.
license: GPL-3.0-only
metadata:
  organization: QuantSkills
  organization_url: https://github.com/quantskills
  project_type: skill
  maintainer: WesleyWu2020
  repository: skill-market-moving-average-width-scanning
  repository_url: https://github.com/quantskills/skill-market-moving-average-width-scanning
---

# Market Moving-Average Width Scanning

This independent, unreviewed Community Project is a research-only QuantSkills
skill maintained by `WesleyWu2020`. It measures how many eligible securities trade above trailing
simple moving averages, then combines breadth, index behavior, cross-market
structure, and causal peak evidence into auditable daily artifacts.

## Scope and data

The five supported universes are `all_a`, `hs300`, `zz500`, `chinext`, and
`star50`. Their configured benchmark indices are, respectively, CSI All Share
(`000985.CSI`), CSI 300 (`000300.SH`), CSI 500 (`000905.SH`), ChiNext (`399006.SZ`),
and STAR 50 (`000688.SH`). Membership is point-in-time: all-A membership uses
trade-list, listing-age, suspension, risk-warning, and active-date checks;
index membership uses the latest historical weight snapshot on or before the
analysis date. Prices and index closes come from the configured PandaData
gateway, in forward-adjusted (前复权 / qfq) price mode.

The default backfill range is three years ending on the last completed trading
day. The default configuration is `ma_windows: [5, 20, 60, 120]`, a 250-row
prior-only percentile window, 5/20-day change windows, 60 listing trading days,
coverage gates of 0.90/0.95, low/high percentiles of 0.10/0.90, two confirmation
days, 1% arrangement tolerance, 20-day peak lookback, and a 5% peak drop.

## Configuration

Use `config/defaults.yml` or an explicit YAML file. Required fields are
`rule_version`, `data_version`, `price_mode`, `ma_windows`,
`percentile_window`, `change_windows`, `min_listing_days`, `coverage`, `state`,
`peak`, exactly five `benchmark_names`, and the canonical `benchmark_symbols`
mapping. `price_mode` must be `qfq` (forward-adjusted). Forward-adjusted closes
remove ex-dividend/split gaps so moving-average crossings reflect true price
position rather than corporate-action jumps; note this series is recomputed
retroactively when a new ex-dividend occurs, so `data_version` versions each
publish.
Credentials are process-environment inputs to the gateway only; never put them
in arguments, configuration committed to the repository, logs, or results.

## Outputs

Validated publication writes `latest/market_state.json`, `latest/report.md`,
and `latest/quality.json`; history is stored as Parquet tables for
`universe_membership`, `breadth`, `derived_indicators`, `market_states`,
`index_comparison`, and `pairwise_spreads`. `MANIFEST.json` records the data
date, rule/data/source revisions, date range, validation status, and SHA-256
hash for every published artifact. JSON follows
`references/market_state.schema.json`.

## Quality, states, and limitations

Coverage below 0.90 is `blocked` and produces `unknown`; coverage from 0.90 to
below 0.95 is `warning`; otherwise it is `pass`. Candidate states are
`oversold_ice`, `bottom_repair`, `high_divergence`, `high_boil`, and
`trend_expansion`; ambiguous or insufficiently confirmed rows are
`state_uncertain`, and confirmed states require two consecutive candidate rows.
Evidence is retained with metric, value, threshold, direction, source date, and
support flag. Results are limited by source outages, revisions, survivorship or
membership quality, IPO history, missing long-window prices, forward-adjusted
retroactivity (historical qfq prices shift when a new ex-dividend occurs),
and the fact that breadth is descriptive rather than predictive.

This skill is not a trading system, recommendation engine, forecast, or
personalized financial service. It does not promise returns. All outputs and
answers must state the data date and include: **research and education only;
not investment advice**.

## Community status and license

This Community Project has not been officially reviewed, certified, or approved
by QuantSkills. It is not an official, endorsed, or production-ready offering
of PandaData, any exchange, index provider, QuantSkills, or WesleyWu2020. It is
licensed under GPL-3.0-only. See [LICENSE](LICENSE).

Agents should read the applicable runtime file, this root document, the inner
skill contract, and—when answering from published data—the production lookup
contract.
