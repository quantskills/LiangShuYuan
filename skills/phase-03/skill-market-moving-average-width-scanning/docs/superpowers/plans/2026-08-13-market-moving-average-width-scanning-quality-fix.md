# Market Moving Average Width Scanning Quality Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Harden `compare_markets` so window selection, dates, and coverage columns have one explicit, tested contract.

**Architecture:** Keep the existing fixed structure rules and public output schema. Add small validation checks at the cross-market input boundary: supported/required windows, strict date types, and a single supported coverage column.

**Tech Stack:** Python 3, pandas, pytest.

---

### Task 1: Window-selection contract

**Files:**
- Modify: `market-moving-average-width-scanning/tests/unit/test_cross_market.py`
- Modify: `market-moving-average-width-scanning/src/market_breadth/indicators/cross_market.py`

- [ ] **Step 1: Write failing tests**

Add tests asserting that an unsupported window such as `10`, and a supported selection missing a structure-required window such as `(20, 60, 120)`, raise `ValueError` with a windows-related message.

- [ ] **Step 2: Run focused tests and verify failure**

Run `pytest market-moving-average-width-scanning/tests/unit/test_cross_market.py -q` and confirm the new cases fail because `_validate` currently accepts the selections.

- [ ] **Step 3: Implement minimal validation**

Validate that every selected window is in `_WINDOWS` and that `{5, 20, 60}` is a subset of the selected windows before metric generation.

- [ ] **Step 4: Run focused tests and verify pass**

Run the same focused test command and confirm all cross-market tests pass.

### Task 2: Strict date and coverage contracts

**Files:**
- Modify: `market-moving-average-width-scanning/tests/unit/test_cross_market.py`
- Modify: `market-moving-average-width-scanning/src/market_breadth/indicators/cross_market.py`

- [ ] **Step 1: Write failing tests**

Add parametrized cases replacing a valid date with `20260813` and with `2026-08-13T00:00:00+08:00`, expecting `ValueError`. Add a case adding `ma20_coverage`, expecting `ValueError`.

- [ ] **Step 2: Run focused tests and verify failure**

Run `pytest market-moving-average-width-scanning/tests/unit/test_cross_market.py -q` and confirm these cases fail because pandas currently parses numeric/timezone values and extra coverage fields are accepted.

- [ ] **Step 3: Implement minimal validation**

Reject numeric date values and timezone-aware parsed dates before assigning normalized dates. Reject any coverage field matching `*_coverage` other than the exact `coverage` field. Keep existing numeric/range validation for `coverage`.

- [ ] **Step 4: Run focused tests and verify pass**

Run the focused test file and confirm all tests pass.

### Task 3: Full verification and commit

**Files:**
- Review: `market-moving-average-width-scanning/src/market_breadth/indicators/cross_market.py`
- Review: `market-moving-average-width-scanning/tests/unit/test_cross_market.py`

- [ ] **Step 1: Run the complete suite**

Run `pytest market-moving-average-width-scanning/tests -q` and confirm exit code 0 with no failures.

- [ ] **Step 2: Review the diff**

Run `git diff --check` and inspect `git diff` to ensure only the agreed validation and regression tests are included, while pre-existing untracked build artifacts remain untouched.

- [ ] **Step 3: Commit**

Run `git add market-moving-average-width-scanning/src/market_breadth/indicators/cross_market.py market-moving-average-width-scanning/tests/unit/test_cross_market.py docs/superpowers/specs/2026-08-13-market-moving-average-width-scanning-quality-fix-design.md docs/superpowers/plans/2026-08-13-market-moving-average-width-scanning-quality-fix.md && git commit -m "fix: harden cross-market input contracts"`.
