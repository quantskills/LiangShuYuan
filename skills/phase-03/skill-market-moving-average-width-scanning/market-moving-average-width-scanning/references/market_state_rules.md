# Explainable market state rules

The state engine labels one row at a time using only point-in-time breadth,
change, percentile, benchmark, arrangement, and coverage fields. The labels are
rule classifications, not forecasts.

## Candidate labels

- `bottom_repair`: the lower of MA20 and MA60 breadth percentiles is at or
  below `low_percentile`, MA20's five-day change is positive, and its 20-day
  change is non-negative.
- `oversold_ice`: the lower percentile is at or below `low_percentile`, but
  the repair condition is not met.
- `high_divergence`: the index has a positive 20-day return while MA20's
  20-day change is negative, peak decay is true, or cross-market divergence is
  true.
- `high_boil`: both percentiles are at or above `high_percentile` and
  `cross_confirmation >= 0.6`.
- `trend_expansion`: MA20 and MA60 five-day changes are positive and the
  arrangement is `synchronous_expansion`.

All matched rules are retained. If more than one mutually exclusive candidate
matches, `candidate_state` and `confirmed_state` remain `state_uncertain` and
the complete match list is emitted as `conflicting_rules`.

## Confirmation and quality

A candidate needs `confirm_days` consecutive rows with the same candidate to
become confirmed. The configured seed value is two days. Until then the
confirmed label is `state_uncertain`.

Coverage is classified as `pass` at or above `coverage_warn_below`, `warning`
between `coverage_block_below` and `coverage_warn_below`, and `blocked` below
`coverage_block_below`. A blocked row always has confirmed state `unknown` and
no confidence value; it also resets the confirmation run, so blocked rows can
never contribute to a later confirmation. Warning rows retain their state but
receive a direct coverage penalty. State inputs are normalized to ISO dates,
sorted chronologically, and duplicate state keys are rejected. Required
classifier columns are validated before classification, and all supplied
numeric inputs used by rules or scoring must be finite.

Confirmation scope is independent for each `(universe, rule_version,
data_version)` stream. Rows from different universes or rule/data versions can
never satisfy the same consecutive confirmation run. When a scope column is
not present, the remaining available scope defines the stream.

## Heat score

The locked heat score is:

```text
30 * ma20_pct
+ 25 * ma60_pct
+ 20 * speed_pct
+ 0.15 * arrangement_score
+ 10 * cross_confirmation
```

Arrangement scores are: synchronous expansion 100, short stronger 75, short
repair unconfirmed 65, conflict 50, short weak/long strong 40, short weaker
25, and synchronous contraction 0. The resulting `heat_score` is emitted by
the classifier alongside the state fields.

## Evidence and confidence

Every row carries evidence records with `metric`, `value`, `threshold`,
`direction`, `source_date`, and `supporting`. When available, raw MA20 and MA60
breadth are included even for uncertain or conflicting rows. At least three
non-missing records are required before confidence is reported. The confidence
formula is:

```text
0.35 * coverage_component
+ 0.25 * evidence_agreement
+ 0.20 * threshold_margin
+ 0.20 * cross_confirmation
```

`coverage_component = min(coverage / coverage_warn_below, 1)`. Evidence
agreement is supporting evidence divided by all non-missing evidence
considered. Threshold margin is the smallest normalized distance beyond a
selected rule threshold, clipped to `[0, 1]`; the final confidence is also
clipped to `[0, 1]`.

Divergence and peak-decay signals are emitted as separate warnings and do not
silently replace the base state. Confidence is a quality-of-classification
measure; it is not a probability of a particular market return.
