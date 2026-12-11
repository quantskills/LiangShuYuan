# Inner skill contract

## Pipeline formulas

For security `s`, date `t`, and window `w` in {5, 20, 60, 120}:

* `MA_w(s,t) = mean(close(s,t-w+1), ..., close(s,t))`; fewer than `w` observations yields null.
* `above_maw(s,t) = close(s,t) > MA_w(s,t)`; it is null when the MA is null.
* `breadth(U,w,t) = above_maw_count / calculable_count` over included members of universe `U`.
* `coverage(U,w,t) = calculable_count / eligible_count`.
* `breadth_change_kd = breadth(t) - breadth(t-k)` for k in {5,20}; `breadth_slope_5d = breadth_change_5d / 5`.
* `percentile(x,t) = mean(history <= x)`, where history is exactly the preceding 250 rows in the same universe/window group; the current row is excluded.
* `return_kd = close(t) / close(t-k) - 1`; `drawdown = close / running_max(close) - 1`.
* `new_high_wd` compares today’s close with the maximum of the preceding `w` observations, excluding today.
* `heat_score = 30*ma20_pct + 25*ma60_pct + 20*speed_pct + 0.15*arrangement_score + 10*cross_confirmation`, rounded to six decimals. Arrangement scores are expansion 100, short-stronger 75, repair 65, conflict 50, short-weak-long-strong 40, short-weaker 25, contraction 0.

## Primary keys and universes

Security prices: `(date, symbol)`. Membership: `(date, universe, symbol)`.
Breadth and derived indicators: `(date, universe, ma_window)`. Index features and
divergence: `(benchmark_index, date)`. Market state: `(date, universe,
rule_version, data_version)` when those version fields are present. Pairwise
spreads: `(date, left_index, right_index)`. No key may be null or duplicated.

The exact universe set is `all_a`, `hs300`, `zz500`, `chinext`, `star50`.
Index snapshots are selected on or before the requested date; future snapshots
are never backfilled into history.

## Labels and evidence

Coverage is `blocked` below 0.90, `warning` from 0.90 through below 0.95, and
`pass` at 0.95 or above. Candidate states are `oversold_ice` (both MA20/MA60
percentiles low without repair), `bottom_repair` (low and repairing),
`high_divergence` (positive index return with weakening breadth, peak decay, or
cross-market divergence), `high_boil` (both high percentiles and cross
confirmation >= 0.6), and `trend_expansion` (positive MA20/MA60 five-day
changes with synchronous expansion). Multiple matches become
`state_uncertain`; candidates need two consecutive rows for confirmation;
blocked rows are `unknown`.

Each evidence item has `metric`, `value`, `threshold`, `direction`,
`source_date`, and boolean `supporting`. Optional context includes `date`,
`universe`, `benchmark_index`, `ma_window`, `rule_version`, `state`, and nested
`evidence`. The top-level payload contains `date`, data/rule versions,
`price_mode`, `generated_at`, benchmark symbols, five-universe payloads,
index comparison, pairwise spreads, cross-universe state, and data quality.

## Failure behavior

Reject invalid dates, numeric or timezone-aware dates, null/duplicate primary
keys, non-positive or non-numeric closes, unsupported universes/windows,
future membership snapshots, malformed booleans, missing long-window history,
schema violations, incomplete five-universe/five-index reports, failed
coverage, Parquet schema changes after re-read, and manifest hash mismatches.
Never silently fill, round away, or infer invalid data. Operational gateway or
credential failures return an error; validation failures return a validation
error. A failed fresh batch must not replace a valid publication.

## Success checklist

1. Use a completed trading date and a point-in-time membership snapshot.
2. Load and validate configuration; keep credentials out of all artifacts.
3. Enforce primary keys, causal lagging, schema, and coverage gates.
4. Produce all requested JSON, Markdown, and Parquet artifacts.
5. Re-read Parquet, validate the JSON schema and report completeness, then write
   the manifest last with SHA-256 hashes and `validation_status: pass`.
6. In every user-facing answer state the artifact data date and the
   non-investment-advice disclaimer.
