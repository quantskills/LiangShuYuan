"""Causal, lagged confirmation of breadth peaks."""

from __future__ import annotations

import numpy as np
import pandas as pd

from market_breadth.errors import DataContractError


def confirm_peaks(
    values: pd.Series, lookback: int, min_drop: float
) -> pd.DataFrame:
    """Track trailing peaks and confirm them only after an observed drop."""
    if isinstance(lookback, bool) or not isinstance(lookback, int) or lookback <= 0:
        raise ValueError("lookback must be a positive integer")
    if not isinstance(min_drop, (int, float)) or not np.isfinite(min_drop) or min_drop < 0:
        raise ValueError("min_drop must be non-negative")
    if not isinstance(values, pd.Series):
        raise DataContractError("values must be a Series")
    if values.isna().any():
        raise DataContractError("peak values must be non-null")
    try:
        numeric_values = pd.to_numeric(values, errors="raise")
    except (TypeError, ValueError) as exc:
        raise DataContractError("peak values must be numeric") from exc
    if not np.isfinite(numeric_values.to_numpy(dtype=float)).all():
        raise DataContractError("peak values must be finite")

    ordered = values.copy()
    if isinstance(values.index, pd.RangeIndex):
        pass
    else:
        if values.index.has_duplicates or values.index.isna().any():
            raise DataContractError("peak dates must be unique and non-null")
        if values.index.map(lambda value: isinstance(value, (int, float, np.integer, np.floating))).any():
            raise DataContractError("peak dates must contain valid dates")
        parsed_dates = pd.to_datetime(values.index, errors="coerce")
        if parsed_dates.isna().any():
            raise DataContractError("peak dates must contain valid dates")
        ordered = values.iloc[np.argsort(parsed_dates)]
        ordered.index = pd.DatetimeIndex(ordered.index, freq=None)

    rows: list[dict[str, object]] = []
    for i, current in enumerate(ordered):
        start = max(0, i - lookback + 1)
        local_values = ordered.iloc[start : i + 1].to_numpy(dtype=float)
        peak_index = start + int(np.argmax(local_values))
        peak_value = float(ordered.iloc[peak_index])
        current_value = float(current)
        drop = peak_value - current_value
        rows.append(
            {
                "confirmation_index": i,
                "peak_index": peak_index,
                "peak_date": ordered.index[peak_index],
                "confirmation_date": ordered.index[i],
                "peak_value": peak_value,
                "drop_from_peak": drop,
                "confirmed": bool(peak_index < i and np.isfinite(drop) and drop >= min_drop),
            }
        )
    return pd.DataFrame(rows, index=ordered.index)


__all__ = ["confirm_peaks"]
