# Task 12 Follow-up Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix all remaining Task 12 cache, daily-pipeline, warmup, peak, coverage, and revision-metadata gaps.

**Architecture:** Extend the existing atomic JSON cache contract and add a compact pipeline-result serializer. `run_daily` resolves persisted history from `output_root`, fetches only the required tail with warmup, merges results, and persists the updated envelope. The pure calculation path remains shared by backfill and daily runs.

**Tech Stack:** Python 3.12, pandas, pytest, existing atomic JSON cache and pipeline modules.

---

### Task 1: Establish failing cache and coverage tests

**Files:**
- Modify: `market-moving-average-width-scanning/tests/unit/test_storage.py`
- Create: `market-moving-average-width-scanning/tests/unit/test_task12_followup.py`

- [ ] Write tests that change each cache revision/date-range field and assert a different key or cache miss.
- [ ] Write a test that requests an unavailable trading-date offset and expects `InsufficientCoverageError`.
- [ ] Run the focused tests and confirm they fail for the missing contract behavior.

### Task 2: Implement revision-aware cache metadata

**Files:**
- Modify: `market-moving-average-width-scanning/src/market_breadth/models.py`
- Modify: `market-moving-average-width-scanning/src/market_breadth/config.py`
- Modify: `market-moving-average-width-scanning/src/market_breadth/storage/cache.py`
- Modify: `market-moving-average-width-scanning/src/market_breadth/pipeline/backfill.py`

- [ ] Add backward-compatible `source_revision` settings support.
- [ ] Include rule/data/source revisions and start/end dates in cache keys and envelope validation.
- [ ] Make `trading_date_offset` raise `InsufficientCoverageError` for missing dates or out-of-range offsets.
- [ ] Run cache and coverage tests and confirm they pass.

### Task 3: Integrate peak settings and result revision metadata

**Files:**
- Modify: `market-moving-average-width-scanning/src/market_breadth/pipeline/common.py`
- Modify: `market-moving-average-width-scanning/src/market_breadth/pipeline/backfill.py`
- Modify: `market-moving-average-width-scanning/src/market_breadth/pipeline/daily.py`

- [ ] Apply `confirm_peaks` per universe with `Settings.peak_lookback` and `Settings.peak_min_drop`.
- [ ] Add result metadata and preserve `revision_reason` in quality/output records.
- [ ] Run the peak-toggle and revision-metadata tests and confirm they pass.

### Task 4: Persist and incrementally update historical daily cache

**Files:**
- Modify: `market-moving-average-width-scanning/src/market_breadth/pipeline/backfill.py`
- Modify: `market-moving-average-width-scanning/src/market_breadth/pipeline/daily.py`
- Modify: `market-moving-average-width-scanning/tests/integration/test_pipeline_consistency.py`

- [ ] Serialize pipeline results into the existing atomic cache under `output_root`.
- [ ] Load matching historical records, fetch only the missing tail plus required warmup, merge and persist the updated result.
- [ ] Ensure revisions begin with warmup overlap and preserve `revision_reason` through reload.
- [ ] Assert gateway call ranges and persistent reuse with offline tests.

### Task 5: Full verification and commit

**Files:**
- Review all changed files.

- [ ] Run `python -m pytest market-moving-average-width-scanning/tests -m 'not online' -q`.
- [ ] Run `python -m pytest`.
- [ ] Confirm unrelated untracked `build/` and egg-info remain untouched.
- [ ] Commit with `git add` limited to the design, plan, source, and test files and message `fix: close Task 12 pipeline follow-up gaps`.
