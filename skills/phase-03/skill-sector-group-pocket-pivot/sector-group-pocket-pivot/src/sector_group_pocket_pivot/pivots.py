"""Strict stock-level pocket-pivot gates and signal typing."""

from __future__ import annotations

from math import inf, isfinite

import pandas as pd

from .config import PivotRules
from .models import BaseResult, FailureReason, PivotContext, PivotResult, SignalType

_FAILURE_PRIORITY = (
    FailureReason.INSUFFICIENT_DATA,
    FailureReason.INELIGIBLE_SECURITY,
    FailureReason.CORPORATE_ACTION_MISMATCH,
    FailureReason.ONE_PRICE_LIMIT,
    FailureReason.NO_VALID_BASE,
    FailureReason.INSUFFICIENT_DOWN_DAYS,
    FailureReason.WEAK_PRICE_ACTION,
    FailureReason.VOLUME_NOT_EXCEED_DOWN_DAY,
    FailureReason.LOW_VOLUME_RATIO,
    FailureReason.LOW_CLOSE_LOCATION,
    FailureReason.OVER_EXTENDED,
    FailureReason.LOW_LIQUIDITY,
)


def _value(row: pd.Series, name: str) -> float:
    value = row.get(name, float("nan"))
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def _finite(value: float) -> bool:
    return isfinite(value)


def _row_at(panel: pd.DataFrame, index: object) -> pd.Series:
    if index in panel.index:
        return panel.loc[index]
    if isinstance(index, int):
        return panel.iloc[index]
    raise KeyError(index)


def _rules(context: PivotContext) -> tuple[PivotRules, tuple[FailureReason, ...]]:
    configured = context.rules
    pivot = getattr(configured, "pivot", configured)
    priority = context.failure_priority
    if priority is None:
        priority = getattr(configured, "failure_priority", None)
    selected = tuple(priority or ())
    return pivot, selected + tuple(reason for reason in _FAILURE_PRIORITY if reason not in selected)


def _base_rows(
    panel: pd.DataFrame, base: BaseResult | None, analysis_position: int
) -> pd.DataFrame:
    historical = panel.iloc[:analysis_position]
    if base is None or base.window is None:
        return historical.iloc[0:0]
    if base.end_date is not None and "date" in historical:
        dates = pd.to_datetime(historical["date"])
        historical = historical.loc[dates <= pd.Timestamp(base.end_date)]
    return historical.tail(base.window)


def _signal_type(row: pd.Series, prior: pd.Series, base_high: float) -> SignalType:
    close = _value(row, "adjusted_close")
    prior_close = _value(prior, "adjusted_close")
    if prior_close <= base_high and close > base_high:
        return SignalType.BREAKOUT

    ma_reclaim = any(
        _finite(_value(row, ma))
        and _finite(_value(prior, ma))
        and close > _value(row, ma)
        and prior_close <= _value(prior, ma)
        for ma in ("ma10", "ma20")
    )
    if ma_reclaim:
        return SignalType.MA_RECLAIM
    if close <= base_high:
        return SignalType.IN_BASE
    return SignalType.TREND_CONTINUATION


def detect_pocket_pivot(context: PivotContext) -> PivotResult:
    """Evaluate every strict gate and return all failures deterministically."""
    panel = context.panel
    if not isinstance(panel, pd.DataFrame):
        raise TypeError("PivotContext.panel must be a pandas DataFrame")

    try:
        analysis_position = panel.index.get_loc(context.analysis_index)
        if not isinstance(analysis_position, int):
            analysis_position = int(analysis_position)
        row = _row_at(panel, context.analysis_index)
        prior = panel.iloc[analysis_position - 1]
    except (KeyError, IndexError, TypeError, ValueError):
        return PivotResult(
            symbol=context.symbol,
            analysis_date="",
            primary_failure_reason=FailureReason.INSUFFICIENT_DATA,
            all_failure_reasons=(FailureReason.INSUFFICIENT_DATA,),
            base=context.base,
            eligible=context.eligible,
        )

    pivot, priority = _rules(context)
    failures: set[FailureReason] = set()
    base = context.base
    base_high = base.base_high if base else float("nan")
    required_columns = {
        "date",
        "adjusted_open",
        "adjusted_high",
        "adjusted_low",
        "adjusted_close",
        "adjusted_return",
        "atr20_percent_prior",
        "raw_high",
        "raw_low",
        "raw_volume",
        "prior_volume_ma20",
        "ma10",
        "ma20",
        "raw_amount",
        "prior_amount_ma20",
    }
    if not required_columns.issubset(panel.columns):
        return PivotResult(
            symbol=context.symbol,
            analysis_date="",
            primary_failure_reason=FailureReason.INSUFFICIENT_DATA,
            all_failure_reasons=(FailureReason.INSUFFICIENT_DATA,),
            base=context.base,
            eligible=context.eligible,
        )
    if not context.data_sufficient:
        failures.add(FailureReason.INSUFFICIENT_DATA)
    if not context.eligible:
        failures.add(FailureReason.INELIGIBLE_SECURITY)
    if not context.corporate_action_valid:
        failures.add(FailureReason.CORPORATE_ACTION_MISMATCH)

    raw_high = _value(row, "raw_high")
    raw_low = _value(row, "raw_low")
    adjusted_high = _value(row, "adjusted_high")
    adjusted_low = _value(row, "adjusted_low")
    if (_finite(raw_high) and _finite(raw_low) and raw_high == raw_low) or (
        _finite(adjusted_high) and _finite(adjusted_low) and adjusted_high == adjusted_low
    ):
        failures.add(FailureReason.ONE_PRICE_LIMIT)

    if base is None or not base.valid or not _finite(base_high):
        failures.add(FailureReason.NO_VALID_BASE)

    base_rows = _base_rows(panel, base, analysis_position)
    close = _value(row, "adjusted_close")
    prior_close = _value(prior, "adjusted_close")
    base_close = base_rows.get("adjusted_close", pd.Series(dtype=float))
    all_prior_close = pd.to_numeric(panel["adjusted_close"], errors="coerce").shift(1)
    down_days = base_close < all_prior_close.reindex(base_rows.index)
    down_rows = base_rows.loc[down_days.fillna(False)]
    down_volume = pd.to_numeric(
        down_rows.get("raw_volume", pd.Series(dtype=float)), errors="coerce"
    )
    max_down_volume = (
        float(down_volume.max()) if len(down_volume) and down_volume.notna().all() else float("nan")
    )
    if len(down_rows) == 0 or not _finite(max_down_volume):
        failures.add(FailureReason.INSUFFICIENT_DOWN_DAYS)

    adjusted_return = _value(row, "adjusted_return")
    atr_percent_prior = _value(row, "atr20_percent_prior")
    required_return = (
        max(pivot.min_return, pivot.atr_return_multiplier * atr_percent_prior)
        if _finite(atr_percent_prior)
        else inf
    )
    if not (
        _finite(close)
        and _finite(prior_close)
        and _finite(_value(row, "adjusted_open"))
        and close > prior_close
        and close > _value(row, "adjusted_open")
        and _finite(adjusted_return)
        and adjusted_return >= required_return
    ):
        failures.add(FailureReason.WEAK_PRICE_ACTION)

    volume = _value(row, "raw_volume")
    volume_to_max = (
        volume / max_down_volume
        if _finite(volume) and _finite(max_down_volume) and max_down_volume
        else float("nan")
    )
    if not (_finite(volume_to_max) and volume_to_max >= 1.0):
        failures.add(FailureReason.VOLUME_NOT_EXCEED_DOWN_DAY)

    prior_volume_ma = _value(row, "prior_volume_ma20")
    volume_ratio = (
        volume / prior_volume_ma
        if _finite(volume) and _finite(prior_volume_ma) and prior_volume_ma
        else float("nan")
    )
    if not (_finite(volume_ratio) and volume_ratio >= pivot.min_volume_ratio):
        failures.add(FailureReason.LOW_VOLUME_RATIO)

    bar_range = adjusted_high - adjusted_low
    close_location = (
        (close - adjusted_low) / bar_range if _finite(bar_range) and bar_range else float("nan")
    )
    if not (_finite(close_location) and close_location >= pivot.min_close_location):
        failures.add(FailureReason.LOW_CLOSE_LOCATION)

    ma10 = _value(row, "ma10")
    ma20 = _value(row, "ma20")
    prior_extension = prior_close / base_high - 1.0 if _finite(prior_close) and base_high else inf
    extension10 = close / ma10 - 1.0 if _finite(close) and _finite(ma10) and ma10 else inf
    extension20 = close / ma20 - 1.0 if _finite(close) and _finite(ma20) and ma20 else inf
    if (
        extension10 < pivot.min_ma10_extension
        or extension10 > pivot.max_ma10_extension
        or extension20 > pivot.max_ma20_extension
        or prior_extension > pivot.max_prior_base_extension
    ):
        failures.add(FailureReason.OVER_EXTENDED)

    signal_amount = _value(row, "raw_amount")
    prior_amount = _value(row, "prior_amount_ma20")
    if (
        signal_amount < pivot.min_signal_amount
        or prior_amount < pivot.min_prior_amount
        or not _finite(signal_amount)
        or not _finite(prior_amount)
    ):
        failures.add(FailureReason.LOW_LIQUIDITY)

    all_reasons = tuple(reason for reason in priority if reason in failures)
    primary = all_reasons[0] if all_reasons else None
    strict = not all_reasons
    signal = _signal_type(row, prior, base_high) if strict else None
    date_value = row.get("date", "")
    analysis_date = pd.Timestamp(date_value).date().isoformat() if pd.notna(date_value) else ""
    return PivotResult(
        symbol=context.symbol,
        analysis_date=analysis_date,
        signal_type=signal,
        primary_failure_reason=primary,
        all_failure_reasons=all_reasons,
        base=base,
        eligible=context.eligible,
        is_strict=strict,
        volume_to_max_down_volume=volume_to_max,
        max_down_volume=max_down_volume,
    )
