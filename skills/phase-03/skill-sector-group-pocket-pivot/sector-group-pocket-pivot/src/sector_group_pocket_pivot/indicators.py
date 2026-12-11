from __future__ import annotations

import pandas as pd


def _group_shift(frame: pd.DataFrame, column: str) -> pd.Series:
    return frame.groupby("symbol", sort=False)[column].shift(1)


def _group_rolling_mean(frame: pd.DataFrame, column: str, window: int) -> pd.Series:
    return frame.groupby("symbol", sort=False)[column].transform(
        lambda values: values.rolling(window, min_periods=window).mean()
    )


def add_indicators(panel: pd.DataFrame, *, atr_window: int = 20) -> pd.DataFrame:
    """Add causal price, volatility, moving-average, and liquidity indicators."""
    if atr_window <= 0:
        raise ValueError("atr_window must be positive")

    result = panel.sort_values(["symbol", "date"], kind="mergesort").reset_index(drop=True).copy()
    previous_close = _group_shift(result, "adjusted_close")
    high = result["adjusted_high"]
    low = result["adjusted_low"]
    close = result["adjusted_close"]

    result["adjusted_return"] = close.div(previous_close).sub(1.0)
    true_range_parts = pd.concat(
        [high.sub(low), high.sub(previous_close).abs(), low.sub(previous_close).abs()],
        axis=1,
    )
    result["true_range"] = true_range_parts.max(axis=1, skipna=False)
    result["atr20"] = _group_rolling_mean(result, "true_range", atr_window)
    result["atr20_percent_prior"] = _group_shift(result, "atr20").div(previous_close)
    result["ma10"] = _group_rolling_mean(result, "adjusted_close", 10)
    result["ma20"] = _group_rolling_mean(result, "adjusted_close", 20)
    result["prior_volume_ma20"] = _group_rolling_mean(
        result.assign(_prior_volume=_group_shift(result, "raw_volume")), "_prior_volume", 20
    )
    result["prior_amount_ma20"] = _group_rolling_mean(
        result.assign(_prior_amount=_group_shift(result, "raw_amount")), "_prior_amount", 20
    )

    intraday_denominator = previous_close
    result["intraday_range"] = high.sub(low).div(intraday_denominator)
    bar_range = high.sub(low)
    result["close_location"] = close.sub(low).div(bar_range).where(bar_range.ne(0))
    result["body_gain"] = close.sub(result["adjusted_open"]).div(result["adjusted_open"])
    upper_shadow = high.sub(pd.concat([result["adjusted_open"], close], axis=1).max(axis=1))
    result["upper_shadow_ratio"] = upper_shadow.div(bar_range).where(bar_range.ne(0))

    return result
