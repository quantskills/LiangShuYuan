# Sector Group Pocket Pivot

Sector-group Pocket Pivot resonance scanning skill for research and validation of stock-level Pocket Pivots, Shenwan Level-2 sector states, and fixed-cohort event studies.

The repository provides reproducible offline scans, offline replays, offline validation, and an explicitly opt-in online validation path. Formal inputs are limited to the PandaData gateway or complete, declared offline fixtures; local fixtures do not establish live-data freshness, community review, or tradability.

## Community status

This is community research tooling. It is not an official endorsement by QuantSkills, PandaData, Codex, Claude Code, Hermes, OpenClaw, or any data provider. The repository does not claim external registry acceptance or manual review.

The current publication repository is `quantskills/skill-sector-group-pocket-pivot`, which follows the QuantSkills lowercase, hyphenated naming convention. Repository placement or organization membership does not imply official recognition, certification, or production readiness.

Maintenance: community-maintained by contributors to this repository. License: `GPL-3.0-only`; see `LICENSE`.

## Method background and adaptation

The stock-level rule is informed by the publicly described Pocket Pivot methodology associated with Gil Morales and Chris Kacher. This project independently adapts that background for A-share research by adding Shenwan Level-2 aggregation, point-in-time membership handling, an ex-sector benchmark, deterministic offline validation, and fixed-cohort event studies. Attribution identifies the methodology background only and does not imply review, sponsorship, certification, or endorsement by either author.

## Data, assumptions, and parameters

- Data source: online mode obtains calendars, security status, Shenwan Level-2 membership, and daily bars through the PandaData gateway. Offline mode reads only explicitly supplied fixtures. PandaData is an interface source and does not endorse this project.
- Price and liquidity evidence: price patterns use adjusted bars; volume, amount, trading status, and price-limit fields remain raw and must not be interchanged.
- Point-in-time handling: membership, listing status, and eligibility are evaluated as of the analysis date. Historical scans must not use future constituents or prices.
- Default parameters: base windows are 40/30/20/15 trading days. A sector needs at least 8 eligible members, 90% coverage, 3 current-day signals, a 10% signal rate, a 1.5x rate versus the ex-sector market, a one-sided Fisher value below 0.05, and median signal quality of at least 60. `sector-group-pocket-pivot/config/defaults.yml` is the sole source of truth for the full parameter set and version.
- Statistical interpretation: the market multiple compares a sector with stocks outside that sector. Statistical significance describes signal concentration, not significant future returns.

## Quick start

```bash
uv run python sector-group-pocket-pivot/scripts/validate.py --offline
uv run python sector-group-pocket-pivot/scripts/scan.py --date YYYYMMDD --offline-fixture PATH
uv run python sector-group-pocket-pivot/scripts/event_study.py --offline --offline-fixture PATH
```

Online mode requires an explicit `--online` flag and user-supplied PandaData credentials. Never log or commit credentials. Any online capability not exercised by validation must remain unverified and must not be described as passing.

## Outputs and evidence

Scan outputs carry the rule version, data version, analysis date, coverage, sector states, quality metrics, statistical metrics, warnings, and disclaimer. When citing a result, report count/rate, quality, and statistical evidence separately, and validate the publication manifest and hashes first.

The directory name `sector-group-pocket-pivot-production/` describes the publication layout for research artifacts. It does not mean that the outputs have been live-trading validated or are production-ready. The directory is a local generated-artifact area and is currently excluded from Git; regenerate it with the active rules and pass manifest validation before publishing.

## Known limitations and risk boundaries

- Pocket Pivot and sector resonance are research signals that may be false, delayed, parameter-sensitive, or ineffective in different market regimes.
- Offline tests demonstrate code and fixture behavior only; they do not establish online data completeness, predictive power, or executable orders.
- The event study does not provide a complete model for costs, slippage, price-limit execution, portfolio construction, or exits, so its results are not realizable-return claims.
- Users are responsible for data licenses and account permissions. Credentials, private data, and sensitive generated artifacts must not be committed to a public repository.

## Disclaimer

This project is for research and education only. It is not investment advice, does not promise returns, and does not guarantee data completeness, signal validity, execution quality, or future performance.

See `SKILL.md`, the inner runtime contract, and `references/` for the detailed boundaries.
