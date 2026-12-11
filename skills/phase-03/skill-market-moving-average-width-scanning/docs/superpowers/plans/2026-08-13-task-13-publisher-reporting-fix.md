# Task 13 Publisher and Reporting Quality Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the Task 13 publication and reporting review gaps while preserving atomic, validated production output.

**Architecture:** Treat `latest`, `history`, and `MANIFEST.json` as one transaction protected by the existing lock. Stage and re-read every artifact, snapshot all publication targets including absent first-publication targets, and restore the complete snapshot on any failure. Keep reporting deterministic by mapping states and structures through explicit phrase tables and requiring exactly five configured universes and five benchmark outputs.

**Tech Stack:** Python 3.12, pandas, pyarrow, jsonschema, pytest, fcntl.

---

### Task 1: Add failing reporting contract tests

**Files:** `market-moving-average-width-scanning/tests/unit/test_reporting.py`

- [ ] Assert custom state and structure phrase mappings are rendered.
- [ ] Assert missing, duplicate, or extra universe/index records raise `DataContractError`.
- [ ] Run the focused tests and confirm the new tests fail against ignored phrases and permissive collections.

### Task 2: Add failing publication transaction and artifact-integrity tests

**Files:** `market-moving-average-width-scanning/tests/integration/test_publication.py`

- [ ] Assert manifest contains source revision, start/end dates, and SHA-256 values matching all latest/history files.
- [ ] Assert a failure during history or manifest publication restores latest, history, manifest, and removes all outputs on first publication.
- [ ] Assert tampering/corrupting a staged Parquet artifact is rejected after the canonical re-read.
- [ ] Assert concurrent publishers serialize through the lock without mixed artifacts.
- [ ] Run the focused tests and confirm the new tests fail.

### Task 3: Implement result metadata and deterministic reporting

**Files:** `market-moving-average-width-scanning/src/market_breadth/pipeline/common.py`, `market-moving-average-width-scanning/src/market_breadth/pipeline/backfill.py`, `market-moving-average-width-scanning/src/market_breadth/reporting.py`

- [ ] Carry source revision and calculated date range on `PipelineResult` with backward-compatible defaults and cache round-trip support.
- [ ] Use explicit state and structure phrase mappings, and reject incomplete/duplicate five-universe/five-index payloads before rendering.
- [ ] Preserve the existing evidence-only disclaimer and deterministic output.

### Task 4: Implement full transactional publisher and manifest contract

**Files:** `market-moving-average-width-scanning/src/market_breadth/storage/publisher.py`, `market-moving-average-width-scanning/market-moving-average-width-scanning-production/MANIFEST.example.json`

- [ ] Stage all latest/history artifacts, validate and re-read canonical Parquet files, and verify date coverage and primary keys.
- [ ] Snapshot and restore latest, history, and manifest together, including absent targets on first publication.
- [ ] Include source revision, start date, end date, and checksums for every artifact in the manifest.
- [ ] Keep the lock held for the full transaction and clean temporary files safely.

### Task 5: Verify and commit

- [ ] Run focused tests, the package suite, and the full repository suite.
- [ ] Review the diff and preserve existing unrelated untracked files.
- [ ] Commit the implementation and tests on `main`.
