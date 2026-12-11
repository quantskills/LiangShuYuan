"""Fail-closed validation for event-study and research-aggregation artifacts."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core import (  # noqa: E402
    BASE_REQUIRED_COLUMNS,
    DEFAULT_SELECTION_THRESHOLD,
    MAX_HOLDING_DAYS,
    METHOD_REVISION_CUTOFF,
    OOS_START,
    SCHEMA_VERSION,
    TRAIN_END,
    TRAIN_START,
    DividendArbError,
    calculate_event_return,
    canonical_json,
    is_true,
    normalize_date,
    sha256_file,
    trading_days,
)


ANALYSIS_SCHEMA_VERSION = "3.0.0"
RESEARCH_METHODOLOGY = (
    "dynamic_active_event_equal_weight_cap_5pct_costless_daily_reconstitution"
)
RESEARCH_MAX_EVENT_WEIGHT = 0.05
EVENT_RETURN_TYPES = {
    "gross",
    "tax_adjusted_before_trading_cost",
    "net",
}
LEGACY_ARTIFACT_NAMES = {
    "portfolio_daily.parquet",
    "portfolio_holdings.parquet",
    "portfolio_trades.parquet",
    "portfolio_backtest.svg",
}
FORBIDDEN_RESEARCH_COLUMNS = {
    "shares",
    "share_count",
    "position",
    "position_value",
    "portfolio_weight",
    "target_notional",
    "entry_notional",
    "cash_balance",
    "nav",
    "turnover",
    "commission",
    "slippage",
    "stamp_tax",
    "transaction_cost",
    "transaction_costs",
    "rebalancing_cost",
    "trade",
    "trade_id",
    "slot",
    "slots",
    "capacity_rank",
}


@dataclass
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checks: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return not self.errors

    def require(self) -> None:
        if self.errors:
            joined = "\n- ".join(self.errors)
            raise DividendArbError(f"validation failed:\n- {joined}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "errors": self.errors,
            "warnings": self.warnings,
            "checks": self.checks,
        }


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _numbers_close(
    left: Any,
    right: Any,
    *,
    rel_tol: float = 1e-9,
    abs_tol: float = 1e-11,
) -> bool:
    left_number = _finite_number(left)
    right_number = _finite_number(right)
    return (
        left_number is not None
        and right_number is not None
        and math.isclose(
            left_number,
            right_number,
            rel_tol=rel_tol,
            abs_tol=abs_tol,
        )
    )


def _missing_path_columns(frame: pd.DataFrame) -> list[str]:
    required: list[str] = []
    for offset in range(MAX_HOLDING_DAYS + 1):
        suffix = f"d{offset:02d}"
        required.extend(
            (
                f"path_date_{suffix}",
                f"path_open_{suffix}",
                f"path_close_{suffix}",
                f"path_tradable_{suffix}",
                f"path_reason_{suffix}",
            )
        )
    return sorted(set(required).difference(frame.columns))


def validate_event_frame(
    events: pd.DataFrame,
    *,
    calendar: pd.DataFrame | None = None,
    require_oos: bool = True,
    require_training: bool = True,
) -> ValidationResult:
    """Validate the point-in-time event database and primary return inputs."""

    result = ValidationResult()
    if events is None or events.empty:
        result.errors.append("event database is empty")
        return result

    missing = sorted(set(BASE_REQUIRED_COLUMNS).difference(events.columns))
    missing.extend(_missing_path_columns(events))
    for mode in ("pre", "post"):
        missing.extend(
            sorted(
                {
                    f"{mode}_signal_date",
                    f"{mode}_entry_date",
                    f"{mode}_entry_open",
                    f"{mode}_entry_tradable",
                    f"{mode}_estimated_gross_yield",
                    f"{mode}_estimated_net_yield",
                    f"{mode}_median_amount_20d",
                    f"{mode}_eligible",
                    f"{mode}_reason",
                    f"{mode}_information_available_date",
                    f"{mode}_default_rule",
                }.difference(events.columns)
            )
        )
    missing = sorted(set(missing))
    if missing:
        result.errors.append(f"missing schema columns: {missing}")
        return result

    result.checks["row_count"] = int(len(events))
    result.checks["column_count"] = int(len(events.columns))
    if events["event_id"].isna().any():
        result.errors.append("event_id contains null")
    duplicates = int(events["event_id"].duplicated().sum())
    result.checks["duplicate_event_ids"] = duplicates
    if duplicates:
        result.errors.append(f"event_id is not unique ({duplicates} duplicates)")

    expected_id = (
        events["ts_code"].astype(str)
        + "|"
        + events["announcement_date"].astype(str)
        + "|"
        + events["record_date"].astype(str)
        + "|"
        + events["ex_date"].astype(str)
    )
    mismatch = int(expected_id.ne(events["event_id"].astype(str)).sum())
    result.checks["event_id_mismatches"] = mismatch
    if mismatch:
        result.errors.append(
            f"{mismatch} event_id values do not match the key formula"
        )

    pure_cash = events["div_type"].astype("string").str.lower().eq("cash only")
    any_eligible = events["pre_eligible"].map(is_true) | events[
        "post_eligible"
    ].map(is_true)
    if ((~pure_cash) & any_eligible).any():
        result.errors.append("non-cash-only event is marked eligible")

    cash = pd.to_numeric(events["div_cash_gross"], errors="coerce")
    lot = pd.to_numeric(events["round_lot"], errors="coerce")
    per_share = pd.to_numeric(events["gross_cash_per_share"], errors="coerce")
    valid_units = cash.notna() & lot.gt(0) & per_share.notna()
    unit_mismatch = valid_units & ~np.isclose(
        per_share,
        cash / lot,
        rtol=1e-10,
        atol=1e-12,
        equal_nan=False,
    )
    result.checks["cash_unit_mismatches"] = int(unit_mismatch.sum())
    if unit_mismatch.any():
        result.errors.append(
            f"{int(unit_mismatch.sum())} rows violate div_cash_gross / round_lot"
        )
    if ((~valid_units) & any_eligible).any():
        result.errors.append("eligible rows contain invalid cash units")

    date_order = (
        events["announcement_date"]
        .astype(str)
        .le(events["record_date"].astype(str))
        & events["record_date"].astype(str).lt(events["ex_date"].astype(str))
    )
    result.checks["invalid_date_order"] = int((~date_order).sum())
    if ((~date_order) & any_eligible).any():
        result.errors.append(
            "eligible event has invalid announcement/record/ex-date order"
        )

    if not events["schema_version"].astype(str).eq(SCHEMA_VERSION).all():
        result.errors.append(
            f"schema_version must be exactly {SCHEMA_VERSION} for every row"
        )
    if events["data_as_of"].nunique(dropna=False) != 1:
        result.errors.append("data_as_of must contain one build cutoff")
    data_as_of = normalize_date(events["data_as_of"].iloc[0])
    if data_as_of is None:
        result.errors.append("data_as_of is invalid")
        data_as_of = "00000000"

    for mode in ("pre", "post"):
        expected_entry = (
            events["record_date"] if mode == "pre" else events["ex_date"]
        )
        wrong_entry = events[f"{mode}_entry_date"].notna() & events[
            f"{mode}_entry_date"
        ].astype(str).ne(expected_entry.astype(str))
        if wrong_entry.any():
            result.errors.append(
                f"{int(wrong_entry.sum())} {mode} entry dates violate "
                "strategy definition"
            )
        available = events[f"{mode}_information_available_date"].astype("string")
        signal = events[f"{mode}_signal_date"].astype("string")
        eligible = events[f"{mode}_eligible"].map(is_true)
        lookahead = (
            eligible & available.notna() & signal.notna() & available.gt(signal)
        )
        if lookahead.any():
            result.errors.append(
                f"{int(lookahead.sum())} {mode} eligible rows use information "
                "not available by signal time"
            )
        future_entry = (
            events[f"{mode}_entry_date"].astype("string").notna()
            & events[f"{mode}_entry_date"].astype(str).gt(data_as_of)
        )
        leaked_entry = future_entry & (
            events[f"{mode}_entry_open"].notna()
            | events[f"{mode}_entry_tradable"].notna()
        )
        if leaked_entry.any():
            result.errors.append(
                f"{int(leaked_entry.sum())} {mode} future entries contain "
                "market data"
            )
        if (events[f"{mode}_default_rule"].map(is_true) & ~eligible).any():
            result.errors.append(
                f"{mode}_default_rule selected an ineligible event"
            )

    for offset in range(MAX_HOLDING_DAYS + 1):
        suffix = f"d{offset:02d}"
        dates = events[f"path_date_{suffix}"].astype("string")
        future = dates.notna() & dates.gt(data_as_of)
        leaked = future & (
            events[f"path_open_{suffix}"].notna()
            | events[f"path_close_{suffix}"].notna()
            | events[f"path_tradable_{suffix}"].notna()
            | events[f"path_reason_{suffix}"].notna()
        )
        if leaked.any():
            result.errors.append(
                f"{int(leaked.sum())} future path values leaked at {suffix}"
            )
        if (
            dates.isna()
            & (
                events[f"path_open_{suffix}"].notna()
                | events[f"path_close_{suffix}"].notna()
            )
        ).any():
            result.errors.append(f"path price exists without date at {suffix}")

    adjusted = [
        column
        for column in events.columns
        if column.lower() in {"adj_close", "adj_open", "adj_factor"}
        or column.lower().startswith("adjusted_")
    ]
    if adjusted:
        result.errors.append(
            f"adjusted price columns are forbidden: {adjusted}"
        )

    if calendar is not None and not calendar.empty:
        days = set(trading_days(calendar))
        structurally_valid = ~events["event_status"].astype(str).eq("invalid")
        for column in (
            "record_date",
            "ex_date",
            "pre_signal_date",
            "pre_entry_date",
            "post_signal_date",
            "post_entry_date",
        ):
            present = events.loc[structurally_valid, column].dropna().astype(str)
            off_calendar = present.loc[~present.isin(days)]
            if not off_calendar.empty:
                result.errors.append(
                    f"{column} contains {off_calendar.nunique()} "
                    "non-trading dates"
                )

    training = events["ex_date"].astype(str).between(TRAIN_START, TRAIN_END)
    revision_end = min(data_as_of, METHOD_REVISION_CUTOFF)
    method_revision = events["ex_date"].astype(str).between(
        OOS_START, revision_end
    )
    result.checks["training_rows"] = int(training.sum())
    result.checks["method_revision_backtest_rows"] = int(method_revision.sum())
    if require_training and not training.any():
        result.errors.append("rule-period sample (2021-2024) is empty")
    if require_oos and not method_revision.any():
        result.errors.append(
            "method-revision sample (2025-01-01..2026-07-24) is empty"
        )

    for mode in ("pre", "post"):
        completed = 0
        eligible_rows = events.loc[
            method_revision & events[f"{mode}_eligible"].map(is_true)
        ]
        for event in eligible_rows.to_dict("records"):
            if (
                calculate_event_return(
                    event, mode=mode, holding_days=5
                )
                is not None
            ):
                completed += 1
        result.checks[f"{mode}_method_revision_completed_t5"] = completed
        if require_oos and completed == 0:
            result.errors.append(
                f"{mode} has no completed method-revision T+5 returns"
            )
    return result


def validate_benchmark_frame(
    benchmark: pd.DataFrame,
    *,
    expected_as_of: str | None = None,
) -> ValidationResult:
    """Validate the optional benchmark/trading calendar."""

    result = ValidationResult()
    if benchmark is None or benchmark.empty:
        result.errors.append(
            "benchmark/trading calendar is required for calendar-time research"
        )
        return result
    frame = benchmark.copy()
    missing = sorted(
        {"date", "is_trade", "symbol", "open", "close", "pre_close"}.difference(
            frame.columns
        )
    )
    if missing:
        result.errors.append(f"benchmark missing columns: {missing}")
        return result
    if frame["date"].duplicated().any():
        result.errors.append("benchmark contains duplicate dates")
    if not frame["date"].astype(str).is_monotonic_increasing:
        result.errors.append("benchmark dates are not sorted")
    for column in ("open", "close", "pre_close"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    priced = frame["close"].notna()
    if int(priced.sum()) < 2:
        result.errors.append("benchmark has fewer than two priced trading days")
        last_priced_date = None
    else:
        last_priced_date = str(frame.loc[priced, "date"].max())
        historical = frame["date"].astype(str).le(last_priced_date)
        historical_prices = frame.loc[
            historical, ["open", "close", "pre_close"]
        ]
        if historical_prices.isna().any(axis=1).any():
            result.errors.append("benchmark has interior historical price gaps")
        if historical_prices.le(0).any(axis=1).any():
            result.errors.append(
                "benchmark historical prices contain non-positive values"
            )
        if expected_as_of and last_priced_date != normalize_date(
            expected_as_of, allow_none=False
        ):
            result.errors.append(
                f"benchmark last priced date {last_priced_date} != "
                f"data_as_of {expected_as_of}"
            )
    result.checks.update(
        {
            "row_count": int(len(frame)),
            "priced_rows": int(priced.sum()),
            "future_calendar_rows": int((~priced).sum()),
            "last_priced_date": last_priced_date,
        }
    )
    return result


def _validate_summary(
    item: Mapping[str, Any],
    *,
    label: str,
    result: ValidationResult,
) -> None:
    count = item.get("sample_count")
    if not isinstance(count, int) or count < 0:
        result.errors.append(f"{label} has invalid sample_count")
        return
    for key in (
        "attempted_event_count",
        "unresolved_exit_count",
        "pending_exit_count",
    ):
        value = item.get(key)
        if not isinstance(value, int) or value < 0:
            result.errors.append(f"{label} has invalid {key}")
    if count == 0:
        return
    for key in (
        "mean",
        "median",
        "std",
        "win_rate",
        "q05",
        "q25",
        "q75",
        "q95",
        "max_loss",
        "max_gain",
        "mean_ci95_low",
        "mean_ci95_high",
    ):
        if _finite_number(item.get(key)) is None:
            result.errors.append(f"{label} has null/non-finite {key}")
    win_rate = _finite_number(item.get("win_rate"))
    if win_rate is not None and not 0 <= win_rate <= 1:
        result.errors.append(f"{label} win_rate is outside [0, 1]")
    low = _finite_number(item.get("mean_ci95_low"))
    mean = _finite_number(item.get("mean"))
    high = _finite_number(item.get("mean_ci95_high"))
    if (
        low is not None
        and mean is not None
        and high is not None
        and not low <= mean <= high
    ):
        result.errors.append(f"{label} mean confidence interval is inconsistent")


def _validate_descriptive_block(
    block: Mapping[str, Any],
    *,
    label: str,
    result: ValidationResult,
) -> None:
    required = {
        "start_date",
        "end_date",
        "descriptive_total_compounded_return",
        "descriptive_annualized_return",
        "descriptive_annualized_volatility",
        "descriptive_sharpe_zero_cash_rate",
        "descriptive_maximum_drawdown",
        "analysis_type",
        "is_simulated_trading_strategy",
        "is_self_financing_portfolio_backtest",
        "daily_reconstitution_assumed",
        "transaction_costs_modeled",
        "rebalancing_costs_modeled",
        "all_active_events_participate",
        "hard_slots",
        "capacity_skipped_event_count",
        "same_stock_events_kept_independent",
        "calendar_intervals",
        "active_intervals",
        "zero_active_intervals",
        "maximum_active_events",
        "maximum_event_weight",
        "maximum_invested_fraction",
    }
    missing = sorted(required.difference(block))
    if missing:
        result.errors.append(f"{label} missing keys: {missing}")
        return
    expected_flags = {
        "is_simulated_trading_strategy": False,
        "is_self_financing_portfolio_backtest": False,
        "daily_reconstitution_assumed": True,
        "transaction_costs_modeled": False,
        "rebalancing_costs_modeled": False,
        "all_active_events_participate": True,
        "hard_slots": False,
        "capacity_skipped_event_count": 0,
        "same_stock_events_kept_independent": True,
    }
    for key, expected in expected_flags.items():
        if block.get(key) != expected:
            result.errors.append(
                f"{label}.{key} must be {expected!r}, got {block.get(key)!r}"
            )
    intervals = block.get("calendar_intervals")
    active = block.get("active_intervals")
    zero = block.get("zero_active_intervals")
    if not all(isinstance(value, int) and value >= 0 for value in (intervals, active, zero)):
        result.errors.append(f"{label} has invalid interval counts")
    elif active + zero != intervals:
        result.errors.append(f"{label} active + zero intervals do not reconcile")
    max_weight = _finite_number(block.get("maximum_event_weight"))
    max_exposure = _finite_number(block.get("maximum_invested_fraction"))
    if max_weight is None or not 0 <= max_weight <= RESEARCH_MAX_EVENT_WEIGHT + 1e-12:
        result.errors.append(f"{label} maximum_event_weight exceeds 5%")
    if max_exposure is None or not 0 <= max_exposure <= 1 + 1e-12:
        result.errors.append(f"{label} maximum_invested_fraction is invalid")
    if isinstance(intervals, int) and intervals > 0:
        for key in (
            "descriptive_total_compounded_return",
            "descriptive_annualized_return",
            "descriptive_annualized_volatility",
            "descriptive_maximum_drawdown",
        ):
            if _finite_number(block.get(key)) is None:
                result.errors.append(f"{label} has null/non-finite {key}")


def validate_metrics(
    metrics: Mapping[str, Any],
    *,
    require_oos: bool = True,
) -> ValidationResult:
    """Validate analysis-schema v3 and keep event study as the main result."""

    result = ValidationResult()
    required = {
        "analysis_schema_version",
        "primary_result",
        "auxiliary_result",
        "assumptions",
        "event_statistics",
        "primary_annual_t5",
        "calendar_time_research",
        "sample_boundaries",
        "warnings",
    }
    missing = sorted(required.difference(metrics))
    if missing:
        result.errors.append(f"metrics missing keys: {missing}")
        return result
    if str(metrics.get("analysis_schema_version")) != ANALYSIS_SCHEMA_VERSION:
        result.errors.append(
            f"analysis_schema_version must be {ANALYSIS_SCHEMA_VERSION}"
        )
    stale = sorted(
        {
            "portfolio_backtests",
            "portfolio_methodology",
            "portfolio_accounting",
        }.intersection(metrics)
    )
    if stale:
        result.errors.append(f"legacy portfolio metric blocks are forbidden: {stale}")

    primary = metrics.get("primary_result")
    if not isinstance(primary, Mapping) or primary.get("type") != (
        "independent_event_study"
    ):
        result.errors.append("primary_result must be independent_event_study")
    auxiliary = metrics.get("auxiliary_result")
    if not isinstance(auxiliary, Mapping) or auxiliary.get("type") != (
        "calendar_time_research_aggregation"
    ):
        result.errors.append(
            "auxiliary_result must be calendar_time_research_aggregation"
        )
    elif auxiliary.get("is_simulated_strategy_backtest") is not False:
        result.errors.append(
            "auxiliary_result must explicitly say it is not a simulated backtest"
        )

    assumptions = metrics.get("assumptions")
    if not isinstance(assumptions, Mapping):
        result.errors.append("metrics assumptions must be an object")
        assumptions = {}
    research_config = assumptions.get("research_config")
    if not isinstance(research_config, Mapping) or not _numbers_close(
        research_config.get("max_event_weight"),
        RESEARCH_MAX_EVENT_WEIGHT,
    ):
        result.errors.append("research_config.max_event_weight must be 0.05")
    expected_assumptions = {
        "all_active_events_participate": True,
        "hard_slots": False,
        "same_stock_events_kept_independent": True,
        "research_daily_reconstitution": True,
        "research_transaction_costs_modeled": False,
        "research_rebalancing_costs_modeled": False,
    }
    for key, expected in expected_assumptions.items():
        if assumptions.get(key) != expected:
            result.errors.append(
                f"assumptions.{key} must be {expected!r}"
            )
    if assumptions.get("research_weight_rule") != (
        "min(0.05, 1 / active_event_count)"
    ):
        result.errors.append("research_weight_rule is missing or changed")

    statistics = metrics.get("event_statistics")
    if not isinstance(statistics, list) or not statistics:
        result.errors.append("event_statistics is empty")
        statistics = []
    groups: dict[tuple[str, int, str], set[str]] = {}
    seen_rows: set[tuple[str, int, str, str]] = set()
    for index, raw_item in enumerate(statistics):
        if not isinstance(raw_item, Mapping):
            result.errors.append(f"event_statistics[{index}] is not an object")
            continue
        item = raw_item
        mode = str(item.get("mode"))
        sample = str(item.get("sample"))
        return_type = str(item.get("return_type"))
        try:
            holding_days = int(item.get("holding_days"))
        except (TypeError, ValueError):
            result.errors.append(
                f"event_statistics[{index}] has invalid holding_days"
            )
            continue
        key = (mode, holding_days, sample)
        row_key = (*key, return_type)
        if row_key in seen_rows:
            result.errors.append(
                f"duplicate event statistic row: {row_key}"
            )
        seen_rows.add(row_key)
        groups.setdefault(key, set()).add(return_type)
        _validate_summary(
            item,
            label=f"event_statistics[{index}]",
            result=result,
        )
    for key, return_types in groups.items():
        if return_types != EVENT_RETURN_TYPES:
            result.errors.append(
                f"event statistics {key} return types {sorted(return_types)} "
                f"!= {sorted(EVENT_RETURN_TYPES)}"
            )
    if not {"pre", "post"}.issubset({key[0] for key in groups}):
        result.errors.append("event_statistics must cover both modes")
    if require_oos:
        for mode in ("pre", "post"):
            matching = [
                item
                for item in statistics
                if isinstance(item, Mapping)
                and item.get("mode") == mode
                and item.get("sample") == "method_revision_backtest"
                and item.get("return_type") == "net"
                and int(item.get("holding_days") or -1) == 5
            ]
            if not matching or int(matching[0].get("sample_count") or 0) <= 0:
                result.errors.append(
                    f"{mode} method-revision T+5 net event statistics are empty"
                )

    annual = metrics.get("primary_annual_t5")
    if not isinstance(annual, list):
        result.errors.append("primary_annual_t5 must be a list")
        annual = []
    elif require_oos and not annual:
        result.errors.append("primary_annual_t5 is empty")
    annual_required = {
        "mode",
        "period",
        "event_count",
        "gross_mean",
        "net_mean",
        "net_median",
        "net_std",
        "net_win_rate",
        "net_q05",
        "net_q25",
        "net_q75",
        "net_q95",
        "net_min",
        "net_max",
    }
    annual_seen: set[tuple[str, str]] = set()
    for index, item in enumerate(annual):
        if not isinstance(item, Mapping):
            result.errors.append(f"primary_annual_t5[{index}] is not an object")
            continue
        missing_annual = annual_required.difference(item)
        if missing_annual:
            result.errors.append(
                f"primary_annual_t5[{index}] missing keys: "
                f"{sorted(missing_annual)}"
            )
            continue
        mode = str(item.get("mode"))
        period = str(item.get("period"))
        key = (mode, period)
        if mode not in {"pre", "post"}:
            result.errors.append(f"primary_annual_t5[{index}] invalid mode")
        if period != "all" and not (len(period) == 4 and period.isdigit()):
            result.errors.append(f"primary_annual_t5[{index}] invalid period")
        if key in annual_seen:
            result.errors.append(f"duplicate primary_annual_t5 row: {key}")
        annual_seen.add(key)
        try:
            count = int(item.get("event_count"))
        except (TypeError, ValueError):
            count = -1
        if count <= 0:
            result.errors.append(
                f"primary_annual_t5[{index}] event_count must be positive"
            )
            continue
        numeric_keys = annual_required.difference(
            {"mode", "period", "event_count"}
        )
        if any(_finite_number(item.get(field)) is None for field in numeric_keys):
            result.errors.append(
                f"primary_annual_t5[{index}] contains null/non-finite statistics"
            )
            continue
        ordered = [
            float(item["net_min"]),
            float(item["net_q05"]),
            float(item["net_q25"]),
            float(item["net_median"]),
            float(item["net_q75"]),
            float(item["net_q95"]),
            float(item["net_max"]),
        ]
        if any(left > right + 1e-12 for left, right in zip(ordered, ordered[1:])):
            result.errors.append(
                f"primary_annual_t5[{index}] net distribution is unordered"
            )
        win_rate = float(item["net_win_rate"])
        if not 0 <= win_rate <= 1:
            result.errors.append(
                f"primary_annual_t5[{index}] net_win_rate is outside [0, 1]"
            )
        if float(item["net_std"]) < 0:
            result.errors.append(
                f"primary_annual_t5[{index}] net_std is negative"
            )
    for mode in ("pre", "post"):
        if require_oos and (mode, "all") not in annual_seen:
            result.errors.append(
                f"primary_annual_t5 missing all-period row for {mode}"
            )

    research = metrics.get("calendar_time_research")
    if not isinstance(research, Mapping):
        result.errors.append("calendar_time_research must be an object")
        research = {}
    if research.get("methodology") != RESEARCH_METHODOLOGY:
        result.errors.append("calendar_time_research methodology is invalid")
    disclaimer = str(research.get("disclaimer") or "").lower()
    if (
        "not" not in disclaimer
        or "backtest" not in disclaimer
        or "cost" not in disclaimer
    ):
        result.errors.append(
            "calendar_time_research disclaimer must state non-backtest/no-cost status"
        )
    modes = research.get("modes")
    if not isinstance(modes, Mapping):
        result.errors.append("calendar_time_research.modes must be an object")
        modes = {}
    for mode in ("pre", "post"):
        mode_block = modes.get(mode)
        if not isinstance(mode_block, Mapping):
            result.errors.append(
                f"calendar_time_research.modes missing {mode}"
            )
            continue
        if mode_block.get("methodology") != RESEARCH_METHODOLOGY:
            result.errors.append(f"{mode} research methodology is invalid")
        if mode_block.get("weight_rule") != (
            "event_weight_t = min(0.05, 1 / N_t)"
        ):
            result.errors.append(f"{mode} research weight rule is invalid")
        config = mode_block.get("config")
        if not isinstance(config, Mapping) or not _numbers_close(
            config.get("max_event_weight"), RESEARCH_MAX_EVENT_WEIGHT
        ):
            result.errors.append(f"{mode} research max_event_weight must be 0.05")
        for return_name, key in (
            ("gross", "gross_descriptive_metrics"),
            (
                "tax_adjusted_before_trading_cost",
                "tax_adjusted_before_trading_cost_descriptive_metrics",
            ),
        ):
            description = mode_block.get(key)
            if not isinstance(description, Mapping):
                result.errors.append(f"{mode} research missing {key}")
                continue
            _validate_descriptive_block(
                description,
                label=f"{mode}/{return_name}",
                result=result,
            )
        samples = mode_block.get("sample_aggregations")
        if not isinstance(samples, Mapping):
            result.errors.append(f"{mode} research missing sample_aggregations")
            continue
        required_samples = {"rule_period"}
        if require_oos:
            required_samples.add("method_revision_backtest")
        for sample_name in required_samples:
            sample = samples.get(sample_name)
            if not isinstance(sample, Mapping):
                result.errors.append(
                    f"{mode} research sample missing {sample_name}"
                )
                continue
            gross = sample.get("gross_descriptive_metrics")
            tax = sample.get(
                "tax_adjusted_before_trading_cost_descriptive_metrics"
            )
            if not isinstance(gross, Mapping) or not isinstance(tax, Mapping):
                result.errors.append(
                    f"{mode}/{sample_name} descriptive metrics are missing"
                )
                continue
            _validate_descriptive_block(
                gross,
                label=f"{mode}/{sample_name}/gross",
                result=result,
            )
            _validate_descriptive_block(
                tax,
                label=(
                    f"{mode}/{sample_name}/"
                    "tax_adjusted_before_trading_cost"
                ),
                result=result,
            )
            if (
                require_oos
                and sample_name == "method_revision_backtest"
                and int(gross.get("active_intervals") or 0) == 0
            ):
                result.errors.append(
                    f"{mode} method-revision research aggregation is empty"
                )
    return result


def _required_research_columns() -> tuple[set[str], set[str]]:
    daily = {
        "date",
        "next_date",
        "mode",
        "active_event_count",
        "event_weight",
        "invested_fraction",
        "cash_fraction",
        "gross_return",
        "tax_adjusted_before_trading_cost_return",
        "gross_index",
        "tax_adjusted_before_trading_cost_index",
    }
    constituents = {
        "date",
        "next_date",
        "mode",
        "event_id",
        "ts_code",
        "name",
        "entry_date",
        "exit_date",
        "status",
        "tax_adjustment_provisional",
        "start_open",
        "next_open",
        "gross_cash_per_share_applied",
        "after_tax_cash_per_share_applied",
        "event_weight",
        "gross_event_return",
        "tax_adjusted_before_trading_cost_event_return",
        "gross_contribution",
        "tax_adjusted_before_trading_cost_contribution",
    }
    return daily, constituents


def _forbidden_columns(frame: pd.DataFrame) -> list[str]:
    forbidden: list[str] = []
    for column in frame.columns:
        normalized = str(column).strip().lower()
        if normalized in FORBIDDEN_RESEARCH_COLUMNS:
            forbidden.append(str(column))
            continue
        if any(
            token in normalized
            for token in (
                "fixed_notional",
                "portfolio_",
                "position_",
                "slot_",
                "capacity_skip",
                "rebalancing_fee",
                "price_marking",
                "carried_forward",
            )
        ):
            forbidden.append(str(column))
    return sorted(set(forbidden))


def validate_research_artifacts(
    daily: pd.DataFrame,
    constituents: pd.DataFrame,
    metrics: Mapping[str, Any],
    *,
    calendar: pd.DataFrame | None = None,
) -> ValidationResult:
    """Reconcile every dynamic-N_t interval to its constituent contributions."""

    result = ValidationResult()
    required_daily, required_constituents = _required_research_columns()
    if daily is None or daily.empty:
        result.errors.append("research_daily is empty")
        return result
    if constituents is None or constituents.empty:
        result.errors.append("research_constituents is empty")
        return result
    missing_daily = sorted(required_daily.difference(daily.columns))
    missing_constituents = sorted(
        required_constituents.difference(constituents.columns)
    )
    if missing_daily:
        result.errors.append(
            f"research_daily missing columns: {missing_daily}"
        )
    if missing_constituents:
        result.errors.append(
            "research_constituents missing columns: "
            f"{missing_constituents}"
        )
    if missing_daily or missing_constituents:
        return result
    for label, frame in (
        ("research_daily", daily),
        ("research_constituents", constituents),
    ):
        forbidden = _forbidden_columns(frame)
        if forbidden:
            result.errors.append(
                f"{label} contains portfolio/trade/slot fields: {forbidden}"
            )

    if daily.duplicated(["mode", "date"]).any():
        result.errors.append("research_daily has duplicate mode/date keys")
    if constituents.duplicated(["mode", "date", "event_id"]).any():
        result.errors.append(
            "research_constituents has duplicate mode/date/event_id keys"
        )
    if not set(daily["mode"].astype(str)).issubset({"pre", "post"}):
        result.errors.append("research_daily contains unknown mode")
    if not set(constituents["mode"].astype(str)).issubset({"pre", "post"}):
        result.errors.append("research_constituents contains unknown mode")
    if set(daily["mode"].astype(str)) != {"pre", "post"}:
        result.errors.append("research_daily must contain both modes")
    empty_names = constituents["name"].isna() | constituents[
        "name"
    ].astype("string").str.strip().isin(["", "<NA>", "None", "nan"])
    if empty_names.any():
        result.errors.append(
            "research_constituents contains an empty stock name"
        )
    statuses = set(constituents["status"].astype(str))
    if not statuses.issubset({"completed", "pending"}):
        result.errors.append(
            "research_constituents.status must be completed or pending"
        )
    completed = constituents["status"].astype(str).eq("completed")
    if (
        completed
        & constituents["exit_date"].astype("string").isna()
    ).any():
        result.errors.append("completed constituent is missing exit_date")
    provisional = constituents["tax_adjustment_provisional"]
    valid_provisional = provisional.map(
        lambda value: isinstance(value, (bool, np.bool_))
    )
    if not valid_provisional.all():
        result.errors.append(
            "tax_adjustment_provisional must contain booleans"
        )
    else:
        expected_provisional = (
            constituents["mode"].astype(str).eq("pre")
            & constituents["status"].astype(str).eq("pending")
        )
        if not np.array_equal(
            provisional.astype(bool).to_numpy(),
            expected_provisional.to_numpy(),
        ):
            result.errors.append(
                "tax_adjustment_provisional must be true only for pending "
                "pre-mode constituents"
            )

    daily_numeric = (
        "active_event_count",
        "event_weight",
        "invested_fraction",
        "cash_fraction",
        "gross_return",
        "tax_adjusted_before_trading_cost_return",
        "gross_index",
        "tax_adjusted_before_trading_cost_index",
    )
    constituent_numeric = (
        "start_open",
        "next_open",
        "gross_cash_per_share_applied",
        "after_tax_cash_per_share_applied",
        "event_weight",
        "gross_event_return",
        "tax_adjusted_before_trading_cost_event_return",
        "gross_contribution",
        "tax_adjusted_before_trading_cost_contribution",
    )
    numeric_daily = {
        column: pd.to_numeric(daily[column], errors="coerce")
        for column in daily_numeric
    }
    numeric_constituents = {
        column: pd.to_numeric(constituents[column], errors="coerce")
        for column in constituent_numeric
    }
    for column, values in numeric_daily.items():
        if values.isna().any() or not np.isfinite(values.to_numpy()).all():
            result.errors.append(
                f"research_daily.{column} contains null/non-finite values"
            )
    for column, values in numeric_constituents.items():
        if values.isna().any() or not np.isfinite(values.to_numpy()).all():
            result.errors.append(
                "research_constituents."
                f"{column} contains null/non-finite values"
            )
    if result.errors:
        return result
    for column in ("start_open", "next_open"):
        if numeric_constituents[column].le(0).any():
            result.errors.append(
                f"research_constituents.{column} must be strictly positive"
            )
    for column in (
        "gross_cash_per_share_applied",
        "after_tax_cash_per_share_applied",
    ):
        if numeric_constituents[column].lt(0).any():
            result.errors.append(
                f"research_constituents.{column} must be non-negative"
            )

    ordered_constituents = constituents.assign(
        mode=constituents["mode"].astype(str),
        date=constituents["date"].astype(str),
    ).sort_values(["mode", "event_id", "date"])
    for (mode, event_id), event_rows in ordered_constituents.groupby(
        ["mode", "event_id"],
        sort=False,
    ):
        event_rows = event_rows.copy()
        gross_applied = pd.to_numeric(
            event_rows["gross_cash_per_share_applied"],
            errors="raise",
        )
        tax_applied = pd.to_numeric(
            event_rows["after_tax_cash_per_share_applied"],
            errors="raise",
        )
        if mode == "post":
            if not gross_applied.abs().le(1e-14).all() or not (
                tax_applied.abs().le(1e-14).all()
            ):
                result.errors.append(
                    f"post event {event_id} contains dividend cash"
                )
        else:
            gross_rows = gross_applied.gt(1e-14)
            tax_rows = tax_applied.gt(1e-14)
            if int(gross_rows.sum()) > 1 or int(tax_rows.sum()) > 1:
                result.errors.append(
                    f"pre event {event_id} applies dividend cash more than once"
                )
            if not gross_rows.equals(tax_rows):
                result.errors.append(
                    f"pre event {event_id} gross/tax cash enter on different rows"
                )
            if (tax_applied > gross_applied + 1e-12).any():
                result.errors.append(
                    f"pre event {event_id} after-tax cash exceeds gross cash"
                )
        gross_after = gross_applied.cumsum()
        gross_before = gross_after.shift(fill_value=0.0)
        tax_after = tax_applied.cumsum()
        tax_before = tax_after.shift(fill_value=0.0)
        start_open = pd.to_numeric(event_rows["start_open"], errors="raise")
        next_open = pd.to_numeric(event_rows["next_open"], errors="raise")
        expected_gross_return = (
            next_open + gross_after
        ) / (start_open + gross_before) - 1
        expected_tax_return = (
            next_open + tax_after
        ) / (start_open + tax_before) - 1
        if not np.allclose(
            pd.to_numeric(
                event_rows["gross_event_return"], errors="raise"
            ),
            expected_gross_return,
            rtol=1e-10,
            atol=1e-12,
        ):
            result.errors.append(
                f"event {event_id} gross return does not reconcile to "
                "raw opens and cumulative cash"
            )
        if not np.allclose(
            pd.to_numeric(
                event_rows[
                    "tax_adjusted_before_trading_cost_event_return"
                ],
                errors="raise",
            ),
            expected_tax_return,
            rtol=1e-10,
            atol=1e-12,
        ):
            result.errors.append(
                f"event {event_id} tax-adjusted return does not reconcile to "
                "raw opens and cumulative cash"
            )

    count = numeric_daily["active_event_count"]
    if (count < 0).any() or not np.isclose(
        count,
        np.round(count),
        rtol=0,
        atol=1e-12,
    ).all():
        result.errors.append("active_event_count must be a non-negative integer")
    expected_weight = pd.Series(
        np.where(
            count.gt(0),
            np.minimum(RESEARCH_MAX_EVENT_WEIGHT, 1.0 / count.clip(lower=1)),
            0.0,
        ),
        index=daily.index,
    )
    expected_exposure = count * expected_weight
    expected_cash = 1 - expected_exposure
    if not np.allclose(
        numeric_daily["event_weight"],
        expected_weight,
        rtol=1e-10,
        atol=1e-12,
    ):
        result.errors.append("event_weight != min(5%, 1 / N_t)")
    if not np.allclose(
        numeric_daily["invested_fraction"],
        expected_exposure,
        rtol=1e-10,
        atol=1e-12,
    ):
        result.errors.append("invested_fraction != N_t * event_weight")
    if not np.allclose(
        numeric_daily["cash_fraction"],
        expected_cash,
        rtol=1e-10,
        atol=1e-12,
    ):
        result.errors.append("cash_fraction != 1 - invested_fraction")
    if (numeric_daily["invested_fraction"] < -1e-12).any() or (
        numeric_daily["invested_fraction"] > 1 + 1e-12
    ).any():
        result.errors.append("research exposure is outside [0, 1]")

    daily_keys = pd.MultiIndex.from_frame(
        daily[["mode", "date"]].astype(str)
    )
    constituent_counts = (
        constituents.assign(
            mode=constituents["mode"].astype(str),
            date=constituents["date"].astype(str),
        )
        .groupby(["mode", "date"], sort=False)
        .size()
        .reindex(daily_keys, fill_value=0)
        .to_numpy()
    )
    if not np.array_equal(
        constituent_counts.astype(int),
        count.astype(int).to_numpy(),
    ):
        result.errors.append(
            "active_event_count does not equal all constituent rows"
        )

    daily_weight_map = pd.Series(
        numeric_daily["event_weight"].to_numpy(),
        index=daily_keys,
    )
    constituent_keys = pd.MultiIndex.from_frame(
        constituents[["mode", "date"]].astype(str)
    )
    mapped_weight = daily_weight_map.reindex(constituent_keys).to_numpy()
    if np.isnan(mapped_weight).any():
        result.errors.append("constituent interval is missing from research_daily")
    elif not np.allclose(
        numeric_constituents["event_weight"],
        mapped_weight,
        rtol=1e-10,
        atol=1e-12,
    ):
        result.errors.append(
            "constituent event_weight differs from interval weight"
        )
    for return_column, contribution_column in (
        ("gross_event_return", "gross_contribution"),
        (
            "tax_adjusted_before_trading_cost_event_return",
            "tax_adjusted_before_trading_cost_contribution",
        ),
    ):
        expected_contribution = (
            numeric_constituents["event_weight"]
            * numeric_constituents[return_column]
        )
        if not np.allclose(
            numeric_constituents[contribution_column],
            expected_contribution,
            rtol=1e-10,
            atol=1e-12,
        ):
            result.errors.append(
                f"{contribution_column} != event_weight * {return_column}"
            )

    sums = (
        constituents.assign(
            mode=constituents["mode"].astype(str),
            date=constituents["date"].astype(str),
        )
        .groupby(["mode", "date"], sort=False)[
            [
                "gross_contribution",
                "tax_adjusted_before_trading_cost_contribution",
            ]
        ]
        .sum()
        .reindex(daily_keys, fill_value=0.0)
    )
    if not np.allclose(
        numeric_daily["gross_return"],
        pd.to_numeric(sums["gross_contribution"], errors="coerce"),
        rtol=1e-10,
        atol=1e-12,
    ):
        result.errors.append(
            "daily gross_return does not equal constituent contributions"
        )
    if not np.allclose(
        numeric_daily["tax_adjusted_before_trading_cost_return"],
        pd.to_numeric(
            sums["tax_adjusted_before_trading_cost_contribution"],
            errors="coerce",
        ),
        rtol=1e-10,
        atol=1e-12,
    ):
        result.errors.append(
            "daily tax-adjusted return does not equal constituent contributions"
        )

    for mode in ("pre", "post"):
        mode_daily = daily.loc[daily["mode"].astype(str).eq(mode)].copy()
        if mode_daily.empty:
            continue
        mode_daily = mode_daily.sort_values("date")
        if not mode_daily["date"].astype(str).is_monotonic_increasing:
            result.errors.append(f"{mode} research dates are not sorted")
        if not mode_daily["date"].astype(str).lt(
            mode_daily["next_date"].astype(str)
        ).all():
            result.errors.append(f"{mode} research interval is not forward")
        if len(mode_daily) > 1 and not (
            mode_daily["next_date"].astype(str).iloc[:-1].to_numpy()
            == mode_daily["date"].astype(str).iloc[1:].to_numpy()
        ).all():
            result.errors.append(f"{mode} research calendar has interval gaps")
        gross_index = (
            1
            + pd.to_numeric(mode_daily["gross_return"], errors="raise")
        ).cumprod()
        tax_index = (
            1
            + pd.to_numeric(
                mode_daily[
                    "tax_adjusted_before_trading_cost_return"
                ],
                errors="raise",
            )
        ).cumprod()
        if not np.allclose(
            pd.to_numeric(mode_daily["gross_index"], errors="raise"),
            gross_index,
            rtol=1e-10,
            atol=1e-12,
        ):
            result.errors.append(f"{mode} gross_index does not compound")
        if not np.allclose(
            pd.to_numeric(
                mode_daily["tax_adjusted_before_trading_cost_index"],
                errors="raise",
            ),
            tax_index,
            rtol=1e-10,
            atol=1e-12,
        ):
            result.errors.append(
                f"{mode} tax-adjusted index does not compound"
            )

        mode_metrics = (
            metrics.get("calendar_time_research", {})
            .get("modes", {})
            .get(mode, {})
        )
        if not isinstance(mode_metrics, Mapping):
            result.errors.append(
                f"cannot reconcile {mode}: metrics block is missing"
            )
            continue
        diagnostics = mode_metrics.get("gross_descriptive_metrics", {})
        tax_diagnostics = mode_metrics.get(
            "tax_adjusted_before_trading_cost_descriptive_metrics", {}
        )
        expected_diagnostics = {
            "calendar_intervals": int(len(mode_daily)),
            "active_intervals": int(
                pd.to_numeric(
                    mode_daily["active_event_count"], errors="raise"
                )
                .gt(0)
                .sum()
            ),
            "zero_active_intervals": int(
                pd.to_numeric(
                    mode_daily["active_event_count"], errors="raise"
                )
                .eq(0)
                .sum()
            ),
            "maximum_active_events": int(
                pd.to_numeric(
                    mode_daily["active_event_count"], errors="raise"
                ).max()
            ),
        }
        for key, expected in expected_diagnostics.items():
            if diagnostics.get(key) != expected:
                result.errors.append(
                    f"{mode} metrics {key} != research_daily"
                )
        gross_total = float(gross_index.iloc[-1] - 1)
        tax_total = float(tax_index.iloc[-1] - 1)
        if not _numbers_close(
            diagnostics.get("descriptive_total_compounded_return"),
            gross_total,
        ):
            result.errors.append(
                f"{mode} gross descriptive total does not reconcile"
            )
        if not _numbers_close(
            tax_diagnostics.get("descriptive_total_compounded_return"),
            tax_total,
        ):
            result.errors.append(
                f"{mode} tax-adjusted descriptive total does not reconcile"
            )

    if calendar is not None:
        if calendar.empty or not {"date", "is_trade"}.issubset(
            calendar.columns
        ):
            result.errors.append(
                "cannot reconcile research intervals without a valid "
                "benchmark trading calendar"
            )
        else:
            market_dates = sorted(
                set(
                    calendar.loc[
                        calendar["is_trade"].map(is_true), "date"
                    ].astype(str)
                )
            )
            adjacent_pairs = set(zip(market_dates[:-1], market_dates[1:]))
            observed_pairs = set(
                zip(
                    daily["date"].astype(str),
                    daily["next_date"].astype(str),
                )
            )
            invalid_pairs = sorted(observed_pairs.difference(adjacent_pairs))
            if invalid_pairs:
                result.errors.append(
                    "research intervals are not adjacent benchmark trading "
                    f"dates: {invalid_pairs[:5]}"
                )

    same_stock_overlap = int(
        (
            constituents.groupby(["mode", "date", "ts_code"]).size() - 1
        )
        .clip(lower=0)
        .sum()
    )
    result.checks = {
        "daily_rows": int(len(daily)),
        "constituent_rows": int(len(constituents)),
        "modes": sorted(set(daily["mode"].astype(str))),
        "same_stock_overlap_rows_allowed": same_stock_overlap,
        "weight_rule": "min(5%, 1/N_t)",
        "all_constituents_reconciled": not result.errors,
    }
    return result


def write_parquet_verified(
    frame: pd.DataFrame,
    path: Path,
    *,
    primary_key: str | None = None,
) -> dict[str, Any]:
    """Write Zstandard Parquet and verify pandas/pyarrow round trips."""

    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(
        path,
        engine="pyarrow",
        compression="zstd",
        index=False,
    )
    pandas_read = pd.read_parquet(path, engine="pyarrow")
    arrow_table = pq.read_table(path)
    if len(pandas_read) != len(frame) or arrow_table.num_rows != len(frame):
        raise DividendArbError(
            f"Parquet row-count round trip failed for {path}"
        )
    if list(pandas_read.columns) != list(frame.columns):
        raise DividendArbError(f"Parquet column round trip failed for {path}")
    if primary_key:
        if primary_key not in pandas_read:
            raise DividendArbError(
                f"primary key {primary_key} missing after round trip"
            )
        if (
            pandas_read[primary_key].isna().any()
            or pandas_read[primary_key].duplicated().any()
        ):
            raise DividendArbError(
                f"primary key {primary_key} invalid after round trip"
            )
        original = sorted(frame[primary_key].astype(str).tolist())
        restored = sorted(pandas_read[primary_key].astype(str).tolist())
        if original != restored:
            raise DividendArbError(
                f"primary key {primary_key} changed after round trip"
            )
    metadata = pq.ParquetFile(path).metadata
    codecs: set[str] = set()
    for row_group in range(metadata.num_row_groups):
        group = metadata.row_group(row_group)
        for column in range(group.num_columns):
            codecs.add(str(group.column(column).compression).upper())
    if codecs and codecs != {"ZSTD"}:
        raise DividendArbError(
            f"Parquet compression is not uniformly ZSTD: {codecs}"
        )
    return {
        "path": path.name,
        "rows": int(len(frame)),
        "columns": int(len(frame.columns)),
        "size_bytes": int(path.stat().st_size),
        "sha256": sha256_file(path),
        "compression": sorted(codecs),
    }


def validate_manifest(
    manifest: Mapping[str, Any],
    *,
    data_dir: Path,
) -> ValidationResult:
    """Validate hashes, row counts and the absence of legacy artifacts."""

    result = ValidationResult()
    required = {
        "schema_version",
        "build_date",
        "data_as_of",
        "data_range",
        "row_count",
        "default_parameters",
        "thresholds",
        "files",
    }
    missing = sorted(required.difference(manifest))
    if missing:
        result.errors.append(f"manifest missing keys: {missing}")
        return result
    if str(manifest.get("schema_version")) != SCHEMA_VERSION:
        result.errors.append("manifest schema_version mismatch")
    analysis_version = manifest.get("analysis_schema_version")
    if analysis_version is not None and str(analysis_version) != (
        ANALYSIS_SCHEMA_VERSION
    ):
        result.errors.append("manifest analysis_schema_version mismatch")
    files = manifest.get("files")
    if not isinstance(files, Mapping):
        result.errors.append("manifest files must be an object")
        return result
    legacy_entries = [
        str(relative)
        for relative in files
        if Path(str(relative)).name in LEGACY_ARTIFACT_NAMES
    ]
    if legacy_entries:
        result.errors.append(
            f"manifest contains legacy portfolio artifacts: {legacy_entries}"
        )
    for relative, metadata in files.items():
        if not isinstance(metadata, Mapping):
            result.errors.append(
                f"manifest metadata is not an object: {relative}"
            )
            continue
        if metadata.get("path") != relative:
            result.errors.append(
                f"manifest path mismatch: {relative} != "
                f"{metadata.get('path')}"
            )
        path = data_dir / str(relative)
        if not path.is_file():
            result.errors.append(f"manifest file missing: {relative}")
            continue
        expected_size = metadata.get("size_bytes")
        if not isinstance(expected_size, int) or (
            expected_size != path.stat().st_size
        ):
            result.errors.append(f"manifest size mismatch: {relative}")
        if metadata.get("sha256") != sha256_file(path):
            result.errors.append(f"manifest hash mismatch: {relative}")
        expected_rows = metadata.get("rows")
        if expected_rows is not None and path.suffix.lower() == ".parquet":
            if not isinstance(expected_rows, int) or expected_rows < 0:
                result.errors.append(
                    f"manifest row count is invalid: {relative}"
                )
            elif expected_rows != int(
                pq.ParquetFile(path).metadata.num_rows
            ):
                result.errors.append(
                    f"manifest row-count mismatch: {relative}"
                )
    required_research = {
        "reports/research_daily.parquet",
        "reports/research_constituents.parquet",
    }
    if not required_research.issubset({str(value) for value in files}):
        result.errors.append(
            "manifest is missing required research Parquet hashes"
        )
    return result


def validate_frozen_rules(
    events: pd.DataFrame,
    manifest: Mapping[str, Any],
    metrics: Mapping[str, Any] | None = None,
) -> ValidationResult:
    """Validate the fixed 2% rule and its event-level selection flags."""

    result = ValidationResult()
    thresholds = manifest.get("thresholds", {})
    defaults = manifest.get("default_parameters", {})
    if isinstance(defaults, Mapping) and "selection_quantile" in defaults:
        result.errors.append(
            "legacy default_parameters.selection_quantile is forbidden"
        )
    if not isinstance(defaults, Mapping) or not math.isclose(
        float(defaults.get("selection_threshold", math.nan)),
        DEFAULT_SELECTION_THRESHOLD,
        rel_tol=0.0,
        abs_tol=1e-12,
    ):
        result.errors.append(
            "default_parameters.selection_threshold must be fixed at 0.02"
        )
    for mode, field in (
        ("pre", "pre_estimated_net_yield"),
        ("post", "post_estimated_gross_yield"),
    ):
        threshold = (
            thresholds.get(field)
            if isinstance(thresholds, Mapping)
            else None
        )
        if threshold is None:
            result.errors.append(f"manifest threshold missing: {field}")
            continue
        if isinstance(thresholds, Mapping) and not math.isclose(
            float(thresholds.get("fixed_value", math.nan)),
            DEFAULT_SELECTION_THRESHOLD,
            rel_tol=0.0,
            abs_tol=1e-12,
        ):
            result.errors.append("thresholds.fixed_value must be 0.02")
        eligible = events[f"{mode}_eligible"].map(is_true)
        if not math.isclose(
            float(threshold),
            DEFAULT_SELECTION_THRESHOLD,
            rel_tol=0.0,
            abs_tol=1e-12,
        ):
            result.errors.append(
                f"{mode} fixed threshold mismatch: "
                f"{threshold} != {DEFAULT_SELECTION_THRESHOLD}"
            )
        expected = eligible & pd.to_numeric(
            events[field], errors="coerce"
        ).ge(float(threshold))
        actual = events[f"{mode}_default_rule"].map(is_true)
        if expected.ne(actual).any():
            result.errors.append(
                f"{mode}_default_rule has "
                f"{int(expected.ne(actual).sum())} threshold inconsistencies"
            )
    if metrics is not None and isinstance(defaults, Mapping):
        assumptions = metrics.get("assumptions", {})
        if not isinstance(assumptions, Mapping):
            assumptions = {}
        manifest_costs = defaults.get("costs")
        metric_costs = assumptions.get(
            "event_costs", assumptions.get("costs")
        )
        if manifest_costs is not None and manifest_costs != metric_costs:
            result.errors.append(
                "manifest and metrics event-cost assumptions differ"
            )
        manifest_research = defaults.get(
            "research", defaults.get("research_config")
        )
        if isinstance(manifest_research, Mapping):
            manifest_weight = manifest_research.get(
                "max_event_weight", RESEARCH_MAX_EVENT_WEIGHT
            )
            metric_research = assumptions.get("research_config", {})
            if not isinstance(metric_research, Mapping) or not _numbers_close(
                manifest_weight,
                metric_research.get("max_event_weight"),
            ):
                result.errors.append(
                    "manifest and metrics research weight assumptions differ"
                )
    return result


def validate_artifacts(
    *,
    database_path: Path,
    benchmark_path: Path | None = None,
    manifest_path: Path | None = None,
    metrics_path: Path | None = None,
    require_oos: bool = True,
) -> dict[str, Any]:
    """Validate a complete production candidate and raise on any discrepancy."""

    events = pd.read_parquet(database_path, engine="pyarrow")
    benchmark = (
        pd.read_parquet(benchmark_path, engine="pyarrow")
        if benchmark_path
        else None
    )
    event_result = validate_event_frame(
        events,
        calendar=benchmark,
        require_oos=require_oos,
    )
    benchmark_result = (
        validate_benchmark_frame(
            benchmark,
            expected_as_of=(
                str(events["data_as_of"].iloc[0])
                if "data_as_of" in events and not events.empty
                else None
            ),
        )
        if benchmark is not None
        else ValidationResult(
            errors=[
                "benchmark/trading calendar path is required for "
                "calendar-time research"
            ]
        )
    )
    output: dict[str, Any] = {
        "events": event_result.as_dict(),
        "benchmark": benchmark_result.as_dict(),
    }
    all_errors = [*event_result.errors, *benchmark_result.errors]
    metrics: Mapping[str, Any] | None = None
    if metrics_path:
        with metrics_path.open("r", encoding="utf-8") as handle:
            metrics = json.load(handle)
        metrics_result = validate_metrics(metrics, require_oos=require_oos)
        output["metrics"] = metrics_result.as_dict()
        all_errors.extend(metrics_result.errors)
        reports_dir = metrics_path.parent
        research_daily_path = reports_dir / "research_daily.parquet"
        research_constituents_path = (
            reports_dir / "research_constituents.parquet"
        )
        missing_research = [
            path.name
            for path in (
                research_daily_path,
                research_constituents_path,
            )
            if not path.is_file()
        ]
        if missing_research:
            research_result = ValidationResult(
                errors=[
                    "missing required research artifacts: "
                    + ", ".join(sorted(missing_research))
                ]
            )
        else:
            research_result = validate_research_artifacts(
                pd.read_parquet(research_daily_path, engine="pyarrow"),
                pd.read_parquet(
                    research_constituents_path, engine="pyarrow"
                ),
                metrics,
                calendar=benchmark,
            )
        legacy_present = sorted(
            name
            for name in LEGACY_ARTIFACT_NAMES
            if (reports_dir / name).exists()
        )
        if legacy_present:
            research_result.errors.append(
                "legacy fixed-portfolio artifacts are forbidden: "
                + ", ".join(legacy_present)
            )
        output["research_artifacts"] = research_result.as_dict()
        all_errors.extend(research_result.errors)
    if manifest_path:
        with manifest_path.open("r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        manifest_result = validate_manifest(
            manifest,
            data_dir=manifest_path.parent,
        )
        output["manifest"] = manifest_result.as_dict()
        all_errors.extend(manifest_result.errors)
        frozen_result = validate_frozen_rules(events, manifest, metrics)
        output["frozen_rules"] = frozen_result.as_dict()
        all_errors.extend(frozen_result.errors)
    output["passed"] = not all_errors
    output["errors"] = all_errors
    if all_errors:
        raise DividendArbError(
            "\n- ".join(["artifact validation failed", *all_errors])
        )
    return output


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--metrics", type=Path)
    parser.add_argument(
        "--allow-empty-oos",
        action="store_true",
        help="Only for small synthetic fixtures; production must not use this.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    output = validate_artifacts(
        database_path=args.database,
        benchmark_path=args.benchmark,
        manifest_path=args.manifest,
        metrics_path=args.metrics,
        require_oos=not args.allow_empty_oos,
    )
    print(canonical_json(output))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (
        DividendArbError,
        OSError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
