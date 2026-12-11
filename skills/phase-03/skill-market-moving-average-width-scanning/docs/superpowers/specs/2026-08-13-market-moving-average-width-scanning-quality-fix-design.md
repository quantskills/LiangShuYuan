# Market Moving Average Width Scanning Quality Fix Design

## Goal

Make the cross-market comparison contract deterministic for selected windows, dates, and coverage fields.

## Contract

- `compare_markets(..., windows=...)` accepts only the configured supported windows `(5, 20, 60, 120)` and requires `5`, `20`, and `60`, because the existing structure rules depend on those windows.
- Dates must be non-null, timezone-naive calendar-compatible values. Numeric values and timezone-aware values are rejected before pandas normalizes them.
- The only accepted coverage field is `coverage`. Any additional column whose name ends in `_coverage` is rejected, so validation and `coverage_status` generation cannot disagree.

## Implementation

Add focused validation helpers in `market_breadth.indicators.cross_market` and call them from `_validate`. Preserve the existing output schema and status thresholds. Add regression tests for unsupported/incomplete windows, numeric/timezone dates, and extra coverage columns; retain the existing valid-window and coverage-status tests.

## Verification

Run the focused cross-market tests followed by the repository's complete pytest suite. Review the final diff and commit the implementation and tests on `main`.
