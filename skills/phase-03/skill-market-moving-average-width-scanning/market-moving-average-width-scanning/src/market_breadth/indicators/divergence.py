"""Benchmark index features and index/breadth divergence detection."""

from __future__ import annotations

from dataclasses import dataclass
from numbers import Real
from typing import Any

import numpy as np
import pandas as pd

from market_breadth.errors import DataContractError
from market_breadth.indicators.changes import trailing_percentile


@dataclass(frozen=True)
class Divergence:
    direction: str
    active: bool
    strength: float
    start_date: Any = None
    duration: int = 1


def add_index_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Add grouped returns, lagged prior-high flags, drawdown, and trend sign."""
    required = {"benchmark_index", "date", "close"}
    if not required.issubset(frame.columns):
        raise DataContractError(f"frame missing required columns: {sorted(required)}")
    if frame[["benchmark_index", "date"]].isna().any().any():
        raise DataContractError("index feature keys must be non-null")
    if frame["date"].map(_is_numeric_date).any():
        raise DataContractError("index feature date must contain valid dates")
    parsed_dates = pd.to_datetime(frame["date"], errors="coerce")
    if parsed_dates.isna().any():
        raise DataContractError("index feature date must contain valid dates")
    normalized = frame.assign(date=parsed_dates)
    if normalized.duplicated(["benchmark_index", "date"]).any():
        raise DataContractError("duplicate index feature keys: benchmark_index,date")
    if frame["close"].map(lambda value: isinstance(value, (bool, np.bool_))).any():
        raise DataContractError("close must be a positive finite number")
    try:
        close = pd.to_numeric(frame["close"], errors="raise")
    except (TypeError, ValueError) as exc:
        raise DataContractError("close must be numeric") from exc
    if (
        close.isna().any()
        or not np.isfinite(close.to_numpy(dtype=float)).all()
        or (close <= 0).any()
    ):
        raise DataContractError("close must be a positive finite number")

    out = normalized.sort_values(["benchmark_index", "date"]).copy()
    out["close"] = pd.to_numeric(out["close"], errors="raise")
    grouped = out.groupby("benchmark_index", sort=False)["close"]
    for window in (1, 5, 20, 60):
        out[f"return_{window}d"] = grouped.pct_change(window, fill_method=None)
    out["index_return_20d"] = out["return_20d"]
    for window in (20, 60, 120):
        prior_high = grouped.transform(lambda value: value.shift(1).rolling(window).max())
        out[f"new_high_{window}d"] = out["close"].gt(prior_high)
    running_high = grouped.cummax()
    out["drawdown"] = out["close"] / running_high - 1.0
    out["trend_sign"] = np.sign(out["return_20d"])
    return out


def add_divergence_metrics(
    frame: pd.DataFrame, percentile_window: int = 250
) -> pd.DataFrame:
    """Add prior-only index-return and breadth-change percentiles.

    The returned percentile columns are the only supported wiring for a
    row-level divergence calculation; each value uses exactly the preceding
    observations within its benchmark group.
    """
    required = {"benchmark_index", "date", "breadth_change_5d"}
    if not required.issubset(frame.columns) or not (
        {"index_return_20d", "return_20d"} & set(frame.columns)
    ):
        raise DataContractError(f"frame missing required columns: {sorted(required)}")
    if frame[["benchmark_index", "date"]].isna().any().any():
        raise DataContractError("divergence keys must be non-null")
    if frame["date"].map(_is_numeric_date).any():
        raise DataContractError("divergence date must contain valid dates")
    parsed_dates = pd.to_datetime(frame["date"], errors="coerce")
    if parsed_dates.isna().any():
        raise DataContractError("divergence date must contain valid dates")
    normalized = frame.assign(date=parsed_dates)
    if normalized.duplicated(["benchmark_index", "date"]).any():
        raise DataContractError("duplicate divergence keys: benchmark_index,date")
    index_column = "index_return_20d" if "index_return_20d" in frame.columns else "return_20d"
    index_returns = _validate_numeric_series(frame[index_column], index_column)
    breadth_changes = _validate_numeric_series(frame["breadth_change_5d"], "breadth_change_5d")

    out = normalized.sort_values(["benchmark_index", "date"]).copy()
    out["index_return_20d"] = index_returns.loc[out.index].to_numpy()
    out["breadth_change_5d"] = breadth_changes.loc[out.index].to_numpy()
    out["index_return_20d_percentile"] = _grouped_percentile(
        out, "index_return_20d", percentile_window
    )
    breadth_column = (
        "breadth_change_20d" if "breadth_change_20d" in out.columns else "breadth_change_5d"
    )
    breadth_values = _validate_numeric_series(out[breadth_column], breadth_column)
    if breadth_column == "breadth_change_20d":
        breadth_values = breadth_values.fillna(out["breadth_change_5d"])
    out[breadth_column] = breadth_values.to_numpy()
    out["breadth_change_percentile"] = _grouped_percentile(
        out, breadth_column, percentile_window
    )
    return out


def detect_divergence(
    *,
    index_return_20d: float | None = None,
    breadth_change_5d: float | None = None,
    breadth_change_20d: float | None = None,
    index_new_high_60d: bool = False,
    breadth_peak_gap: float = 0.0,
    index_return_percentile: float | None = None,
    breadth_change_percentile: float | None = None,
    start_date: Any = None,
    duration: int = 1,
) -> Divergence:
    """Classify opposite-signed benchmark and breadth movement.

    The 20-row breadth change is preferred when present; otherwise the 5-row
    change is used. Percentiles are expected to have been computed from prior
    observations by the caller.
    """
    if not isinstance(index_new_high_60d, (bool, np.bool_)):
        raise DataContractError("index_new_high_60d must be boolean")
    _validate_percentile(index_return_percentile, "index_return_percentile")
    _validate_percentile(breadth_change_percentile, "breadth_change_percentile")
    if isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0:
        raise DataContractError("duration must be a positive integer")
    peak_gap = _finite_or_none(breadth_peak_gap)
    index_value = _finite_or_none(index_return_20d)
    breadth_5d_value = _finite_or_none(breadth_change_5d)
    breadth_value = _coalesce_finite(breadth_change_20d, breadth_change_5d)
    if index_new_high_60d and peak_gap is not None and peak_gap < 0 and index_value is not None and index_value >= 0:
        direction = "index_up_breadth_down"
    elif (
        index_value is not None
        and abs(index_value) <= 0.02
        and breadth_5d_value is not None
        and breadth_5d_value >= 0.10
    ):
        direction = "index_limited_breadth_up"
    elif index_value is None or breadth_value is None:
        direction = "none"
    elif index_value > 0 and breadth_value < 0:
        direction = "index_up_breadth_down"
    elif index_value < 0 and breadth_value > 0:
        direction = "index_down_breadth_up"
    else:
        direction = "none"

    index_percentile = _finite_or_none(index_return_percentile)
    breadth_percentile = _finite_or_none(breadth_change_percentile)
    strength = (
        float(
            np.clip(
                (abs(index_percentile - 0.5) + abs(breadth_percentile - 0.5)) / 2.0,
                0.0,
                1.0,
            )
        )
        if index_percentile is not None and breadth_percentile is not None
        else 0.0
    )
    return Divergence(
        direction=direction,
        active=direction != "none",
        strength=strength,
        start_date=start_date,
        duration=duration,
    )


def _finite_or_none(value: float | None) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise DataContractError("divergence inputs must be numeric") from exc
    if not np.isfinite(result):
        raise DataContractError("divergence inputs must be finite")
    return result


def _coalesce_finite(primary: float | None, fallback: float | None) -> float | None:
    if primary is not None:
        try:
            primary_numeric = float(primary)
        except (TypeError, ValueError) as exc:
            raise DataContractError("divergence inputs must be numeric") from exc
        if not np.isnan(primary_numeric):
            return _finite_or_none(primary_numeric)
    if fallback is None:
        return None
    try:
        fallback_numeric = float(fallback)
    except (TypeError, ValueError) as exc:
        raise DataContractError("divergence inputs must be numeric") from exc
    if np.isnan(fallback_numeric):
        return None
    return _finite_or_none(fallback_numeric)


def _validate_percentile(value: float | None, label: str) -> None:
    if value is None:
        return
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, Real):
        raise DataContractError(f"{label} must be a number in [0, 1]")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise DataContractError(f"{label} must be a number in [0, 1]") from exc
    if not np.isfinite(numeric) or not 0.0 <= numeric <= 1.0:
        raise DataContractError(f"{label} must be a number in [0, 1]")


def _validate_numeric_series(series: pd.Series, label: str) -> pd.Series:
    try:
        numeric = pd.to_numeric(series, errors="raise")
    except (TypeError, ValueError) as exc:
        raise DataContractError(f"{label} must be numeric and finite") from exc
    if not np.isfinite(numeric.dropna().to_numpy(dtype=float)).all():
        raise DataContractError(f"{label} must be numeric and finite, with null warm-up values allowed")
    return numeric


def _grouped_percentile(frame: pd.DataFrame, column: str, window: int) -> pd.Series:
    if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
        raise DataContractError("percentile_window must be a positive integer")
    result = pd.Series(np.nan, index=frame.index, dtype=float)
    for _, group in frame.groupby("benchmark_index", sort=False):
        result.loc[group.index] = trailing_percentile(group[column], window).to_numpy()
    return result


def _is_numeric_date(value: object) -> bool:
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool)


__all__ = [
    "Divergence",
    "add_divergence_metrics",
    "add_index_features",
    "detect_divergence",
]
