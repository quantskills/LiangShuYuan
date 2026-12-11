---
name: alpha-F7
description: Use this skill to build, validate, and backtest the F7 cross-sectional futures factor based on scientific broker-pool consensus.
tags: [quant, alpha, development, future, cross-section]
---

# F7 Cross-Sectional Broker Consensus Factor

## Purpose
Build the F7 futures factor from top-ranked broker position data. The factor measures whether the selected core broker pool agrees on directional open-interest changes for the dominant contract of each futures product, then ranks products cross-sectionally by date.

## Data Scope
- Asset class: Chinese futures.
- Position data: top `rank_max` broker positions, default top 20.
- Contract mapping: use the daily dominant contract for each underlying.
- Default universe: `references/futures_universe_78.csv`.
- Default sample window: positions and quotes start on `20250101`; quotes extend through `20250430` to support forward-return horizons.

## Broker Pool
The default broker pool is selected dynamically by underlying:
- Start from matched dominant-contract position records.
- Rank brokers by open-interest participation share within each underlying.
- Keep brokers with at least `broker_min_share` participation and `broker_min_days` active days.
- Keep at most `broker_top_n` brokers per underlying.

Use `--global-broker-pool` only when a single cross-product broker pool is required.

## Factor Logic
For each `underlying + date + dominant_contract`:

```text
directional_change = change_oi              for long positions
directional_change = -change_oi             for short positions
broker_direction  = sign(sum(directional_change by broker))

bullish_weight = open_interest of brokers with positive broker_direction
bearish_weight = open_interest of brokers with negative broker_direction
consensus_direction = 1 if bullish_weight >= bearish_weight else -1
consensus_ratio = max(bullish_weight, bearish_weight) / total_directional_weight
breadth = max(bullish_broker_count, bearish_broker_count) / active_core_brokers
factor_value = consensus_direction * consensus_ratio * breadth
signal = consensus_direction if consensus_ratio >= consensus_threshold else 0
```

Rows with fewer than `min_active_core_brokers` directional core brokers are dropped from the factor panel.

## Outputs
Running `scripts/factor.py` writes:
- `数据库.parquet`: production factor table.
- `factor_result.csv`: production factor table in CSV form.
- `main_factor_panel.csv`: development panel with forward returns for validation and backtesting.
- `dominant_contract_map.csv`: daily dominant-contract mapping.
- `scientific_broker_pool.csv`: selected broker pool diagnostics.

## Production Fields
The production table includes:
- `factor_id`: `F7`.
- `factor_value`: signed broker-consensus factor, usually between -1 and 1.
- `consensus_ratio`: open-interest-weighted majority share.
- `consensus_direction`: `1` bullish, `-1` bearish, `0` neutral or unavailable.
- `active_core_brokers`: number of directional selected brokers.
- `bullish_core_brokers` / `bearish_core_brokers`: directional broker counts.
- `core_broker_list`: brokers contributing to the day/product signal.
- `selected_broker_count`: number of brokers selected for that underlying.
- `broker_selection_method`: broker-pool construction method.
- `score`: 0-100 transformed score.
- `rank`: daily cross-sectional rank by `factor_value`, descending.
- `signal`: trade direction after applying `consensus_threshold`.
- `consensus_threshold`: default `0.60`.
- `core_brokers`: broker-pool label.

## Commands
Run from the `开发产物` directory.

```bash
python scripts/factor.py --symbols-file references/futures_universe_78.csv --output-dir outputs_scientific_broker_pool
python scripts/validate.py --panel-file outputs_scientific_broker_pool/main_factor_panel.csv
python scripts/backtest.py --panel-file outputs_scientific_broker_pool/main_factor_panel.csv
python scripts/generate_factor_report.py
python scripts/harness.py --root ..
```

To build the canonical production artifact in the sibling production folder:

```bash
python scripts/factor.py --symbols-file references/futures_universe_78.csv --output-dir ../生产产物
python scripts/harness.py --root ..
```

## Validation
Use `scripts/validate.py` for duplicate-key checks, missing-factor checks, train/test Rank IC checks, long-short checks, and quantile-return analysis.

Use `scripts/backtest.py` for daily Rank IC, ICIR, quantile returns, long-short equity, Sharpe, win rate, max drawdown, turnover, and train/test IC comparison.

Use `scripts/harness.py` before delivery. It verifies required files, production Parquet readability, required fields, primary-key uniqueness, nulls, score range, signal values, `factor_id`, dominant-contract roll consistency, and development-panel quality. The harness writes `harness_report.json` and `harness_report.md`.
