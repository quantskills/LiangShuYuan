# Task 12 Follow-up Design

## Goal

Close the remaining Task 12 pipeline contract gaps without changing the shared
calculation API: cache identity must be revision- and range-aware, daily runs
must persist and extend historical results, revisions must include warmup,
configured peak confirmation must be used, missing history must fail clearly,
and revision reasons must survive persistence.

## Design

- Add an explicit `source_revision` to `Settings` (defaulting to `source-v1`
  for existing callers). Cache keys and envelopes include rule, data, source,
  schema, and exact requested date-range values.
- Persist a JSON-serializable `PipelineResult` envelope through the existing
  atomic cache writer under the caller's `output_root`. The daily pipeline
  scans only matching envelopes, loads the most recent history, fetches only
  the missing tail plus warmup, merges the new result, and writes one updated
  historical record. In-memory caching remains an optimization, never the
  source of truth.
- Revision recomputation starts at the earlier of the requested revision date
  and its required warmup date. The returned result and persisted envelope
  carry `revision_reason` metadata.
- `calculate_range` runs `confirm_peaks` per universe using the configured
  `peak_lookback` and `peak_min_drop`; no peak signal is emitted when the
  configured threshold is not met.
- `trading_date_offset` raises `InsufficientCoverageError` when the requested
  offset is outside the supplied calendar rather than silently clamping.

## Testing

Add offline tests for cache invalidation by every revision/range dimension,
persistent output-root reuse and incremental gateway calls, warmup overlap,
peak parameter toggling, insufficient calendar coverage, and revision-reason
round trips. Run the full pytest suite before committing.
