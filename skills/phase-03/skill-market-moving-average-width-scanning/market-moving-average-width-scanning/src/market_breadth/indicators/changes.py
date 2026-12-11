"""Historical breadth percentiles and trading-row change metrics."""

from __future__ import annotations

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view


def trailing_percentile(series: pd.Series, window: int) -> pd.Series:
    """Return each value's percentile among exactly the preceding observations."""
    _validate_window(window, "window")
    vals = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    n = len(vals)
    out = np.full(n, np.nan)
    if n > window:
        prior = sliding_window_view(vals, window)[0:n-window]
        cur = vals[window:n]
        valid = ((~np.isnan(prior)).sum(1) == window) & ~np.isnan(cur)
        frac = ((prior <= cur[:, None]) & ~np.isnan(prior)).sum(1) / window
        out[window:n] = np.where(valid, frac, np.nan)
    return pd.Series(out, index=series.index, dtype=float)


def _grouped_trailing_percentile(
    frame: pd.DataFrame, column: str, window: int
) -> pd.Series:
    result = pd.Series(np.nan, index=frame.index, dtype=float)
    for _, group in frame.groupby(["universe", "ma_window"], sort=False, observed=True):
        values = trailing_percentile(group[column], window)
        result.loc[group.index] = values.to_numpy()
    return result


def _validate_window(window: int, label: str) -> None:
    if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
        raise ValueError(f"{label} must be a positive integer")


def add_change_metrics(
    frame: pd.DataFrame,
    windows: tuple[int, ...],
    percentile_window: int = 250,
) -> pd.DataFrame:
    """Add trading-row breadth changes, slopes, and prior-only percentiles."""
    if not windows or any(
        isinstance(window, bool) or not isinstance(window, int) or window <= 0
        for window in windows
    ):
        raise ValueError("windows must contain positive integers")
    if len(set(windows)) != len(windows):
        raise ValueError("windows must be unique")
    if 5 not in windows:
        raise ValueError("windows must include window 5 for breadth_slope_5d")
    _validate_window(percentile_window, "percentile_window")
    required = {"date", "universe", "ma_window", "breadth"}
    if not required.issubset(frame.columns):
        raise ValueError(f"frame missing required columns: {sorted(required)}")
    if frame.duplicated(["universe", "ma_window", "date"]).any():
        raise ValueError("duplicate change metric keys: universe,ma_window,date")
    out = frame.sort_values(["universe", "ma_window", "date"]).copy()
    grouped = out.groupby(["universe", "ma_window"], sort=False, observed=True)["breadth"]
    for window in windows:
        out[f"breadth_change_{window}d"] = grouped.diff(window)
    out["breadth_slope_5d"] = out["breadth_change_5d"] / 5.0
    out["breadth_percentile"] = _grouped_trailing_percentile(
        out, "breadth", percentile_window
    )
    out["breadth_change_5d_percentile"] = _grouped_trailing_percentile(
        out, "breadth_change_5d", percentile_window
    )
    return out


__all__ = ["add_change_metrics", "trailing_percentile"]
