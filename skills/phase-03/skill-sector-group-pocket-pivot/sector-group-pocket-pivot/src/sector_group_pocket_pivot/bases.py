"""Deterministic candidate-base evaluation and longest-base selection."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import inf

import numpy as np
import pandas as pd

from .config import BaseRules
from .models import BaseResult

_PRICE_COLUMNS = ("adjusted_open", "adjusted_high", "adjusted_low", "adjusted_close")


@dataclass(frozen=True)
class StockArrays:
    """Pre-extracted, date-sorted numpy arrays for one stock."""

    dates: np.ndarray  # int64, nanoseconds (from datetime64[ns])
    adj_open: np.ndarray  # float64
    adj_high: np.ndarray  # float64
    adj_low: np.ndarray  # float64
    adj_close: np.ndarray  # float64
    raw_volume: np.ndarray  # float64
    raw_amount: np.ndarray  # float64
    raw_limit_up: np.ndarray  # float64


def _ratio(numerator: float, denominator: float) -> float:
    if denominator == 0.0:
        return 1.0 if numerator == 0.0 else inf
    return numerator / denominator


def _safe_std(values: pd.Series) -> float:
    if len(values) < 2:
        return 0.0
    return float(values.std(ddof=1))


def _multi_day_returns(close: pd.Series, days: int) -> pd.Series:
    finite_close = close.notna() & np.isfinite(close)
    complete_window = (
        finite_close.astype(int).rolling(days + 1, min_periods=days + 1).sum().eq(days + 1)
    )
    returns = close.div(close.shift(days)).sub(1.0)
    return returns.where(complete_window)


def _market_dates(
    history: pd.DataFrame,
    analysis_date: pd.Timestamp,
    expected_market_dates: Iterable[object] | None,
) -> pd.DatetimeIndex:
    supplied = expected_market_dates
    if supplied is None:
        supplied = history.attrs.get("expected_market_dates")
    if supplied is not None:
        dates = pd.DatetimeIndex(pd.to_datetime(list(supplied))).normalize()
        return dates[dates < analysis_date].drop_duplicates().sort_values()
    observed = pd.DatetimeIndex(pd.to_datetime(history["date"])).normalize()
    observed = observed[observed < analysis_date].drop_duplicates().sort_values()
    return observed


def _empty_result(reasons: tuple[str, ...], diagnostics: dict[str, object]) -> BaseResult:
    return BaseResult(
        window=None,
        base_high=float("nan"),
        base_low=float("nan"),
        base_range=float("nan"),
        contraction_conditions=0,
        normalized_slope=float("nan"),
        valid=False,
        diagnostics=diagnostics,
        validity_reasons=reasons,
    )


def evaluate_candidate(
    history: pd.DataFrame,
    analysis_date: object,
    window: int,
    rules: BaseRules,
    *,
    expected_market_dates: Iterable[object] | None = None,
) -> BaseResult:
    """Evaluate one base ending on the last market row before ``analysis_date``."""
    if window <= 0:
        raise ValueError("window must be positive")
    anchor = pd.Timestamp(analysis_date).normalize()
    if "date" not in history:
        return _empty_result(("INSUFFICIENT_DATA",), {"analysis_date": anchor})

    frame = history.copy()
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    frame = frame.loc[frame["date"] < anchor].sort_values("date", kind="mergesort")
    dates = _market_dates(frame, anchor, expected_market_dates)
    if len(dates) < window:
        return _empty_result(
            ("INSUFFICIENT_COVERAGE",),
            {"analysis_date": anchor, "base_count": len(dates), "required_count": window},
        )
    indexed = frame.drop_duplicates("date").set_index("date").reindex(dates)
    candidate = indexed.iloc[-window:].copy()
    valid_ohlc = candidate.loc[:, _PRICE_COLUMNS].notna().all(axis=1)
    base_count = len(candidate)
    ohlc_count = int(valid_ohlc.sum())
    full_close = indexed["adjusted_close"]
    full_previous_close = full_close.shift(1)
    full_true_range = pd.concat(
        [
            indexed["adjusted_high"].sub(indexed["adjusted_low"]),
            indexed["adjusted_high"].sub(full_previous_close).abs(),
            indexed["adjusted_low"].sub(full_previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1, skipna=False)
    full_atr20 = full_true_range.rolling(20, min_periods=20).mean()
    close = candidate["adjusted_close"]
    previous_close = full_previous_close.iloc[-window:]
    returns = close.div(previous_close).sub(1.0)
    true_range = full_true_range.iloc[-window:]
    valid_returns = returns.notna() & np.isfinite(returns)
    valid_tr = true_range.notna() & np.isfinite(true_range)
    return_count = int(valid_returns.sum())
    tr_count = int(valid_tr.sum())

    base_high = (
        float(candidate.loc[valid_ohlc, "adjusted_high"].max()) if ohlc_count else float("nan")
    )
    base_low = (
        float(candidate.loc[valid_ohlc, "adjusted_low"].min()) if ohlc_count else float("nan")
    )
    base_range = _ratio(base_high - base_low, base_low) if ohlc_count else float("nan")

    valid_rows = candidate.loc[valid_ohlc].copy()
    valid_close = valid_rows["adjusted_close"]
    valid_tr_series = true_range.loc[valid_ohlc].dropna()
    intraday = candidate["adjusted_high"].sub(candidate["adjusted_low"]).div(previous_close)
    intraday = intraday.replace([np.inf, -np.inf], np.nan)

    half = window // 2
    front = candidate.iloc[:half]
    back = candidate.iloc[-half:] if half else candidate.iloc[0:0]
    front_tr = true_range.iloc[:half]
    back_tr = true_range.iloc[-half:] if half else true_range.iloc[0:0]
    front_ret = returns.iloc[:half]
    back_ret = returns.iloc[-half:] if half else returns.iloc[0:0]
    front_intraday = intraday.iloc[:half]
    back_intraday = intraday.iloc[-half:] if half else intraday.iloc[0:0]

    atr_ratio = _ratio(float(back_tr.mean()), float(front_tr.mean()))
    volatility_ratio = _ratio(_safe_std(back_ret), _safe_std(front_ret))
    intraday_ratio = _ratio(float(back_intraday.mean()), float(front_intraday.mean()))
    latest = close.iloc[-5:].dropna()
    latest_range = (
        _ratio(float(latest.max() - latest.min()), float(latest.min())) if len(latest) else inf
    )
    latest_range_ratio = _ratio(latest_range, base_range)

    ma20 = full_close.rolling(20, min_periods=1).mean()
    candidate_ma20 = ma20.iloc[-window:]
    slope = (
        float(np.polyfit(np.arange(len(candidate_ma20)), candidate_ma20.to_numpy(float), 1)[0])
        if len(candidate_ma20) >= 2
        else 0.0
    )
    normalized_slope = _ratio(slope, float(candidate_ma20.mean()))
    five_return_series = _multi_day_returns(close, 5)
    five_return = (
        float(five_return_series.iloc[-1])
        if pd.notna(five_return_series.iloc[-1])
        else float("nan")
    )
    three_return_series = _multi_day_returns(close, 3).dropna()
    three_returns = three_return_series.to_numpy(float)
    max_three_return = float(np.max(three_returns)) if len(three_returns) else float("nan")

    reasons: list[str] = []
    if (
        ohlc_count / base_count < rules.min_coverage
        or return_count / base_count < rules.min_coverage
        or tr_count / base_count < rules.min_coverage
    ):
        reasons.append("INSUFFICIENT_COVERAGE")
    atr_percent_prior = _ratio(
        float(full_atr20.iloc[-1])
        if pd.notna(full_atr20.iloc[-1])
        else float(valid_tr_series.mean())
        if len(valid_tr_series)
        else 0.0,
        float(full_previous_close.iloc[-1])
        if pd.notna(full_previous_close.iloc[-1])
        else float(valid_close.iloc[-1])
        if len(valid_close)
        else 0.0,
    )
    adaptive_range_gate = max(rules.max_range, 4.0 * atr_percent_prior)
    if not np.isfinite(base_range) or base_range > adaptive_range_gate:
        reasons.append("RANGE_GATE")
    contraction_flags = {
        "atr_ratio": atr_ratio <= rules.max_atr_ratio,
        "volatility_ratio": volatility_ratio <= rules.max_volatility_ratio,
        "intraday_range_ratio": intraday_ratio <= rules.max_intraday_range_ratio,
        "latest_range_ratio": latest_range_ratio < rules.latest_range_ratio,
    }
    contraction_conditions = sum(contraction_flags.values())
    if contraction_conditions < rules.min_contraction_conditions:
        reasons.append("INSUFFICIENT_CONTRACTION")
    if (
        not np.isfinite(atr_ratio)
        or not np.isfinite(volatility_ratio)
        or not np.isfinite(intraday_ratio)
        or not np.isfinite(latest_range_ratio)
    ):
        reasons.append("ZERO_DENOMINATOR")
    if not np.isfinite(normalized_slope) or normalized_slope < rules.min_normalized_slope:
        reasons.append("MA20_SLOPE")
    if not np.isfinite(five_return) or five_return > rules.max_six_day_return:
        reasons.append("FIVE_RETURN_LIMIT")
    if not np.isfinite(max_three_return) or max_three_return > rules.max_three_day_return:
        reasons.append("THREE_RETURN_LIMIT")

    diagnostics: dict[str, object] = {
        "analysis_date": anchor,
        "base_count": base_count,
        "front_count": len(front),
        "back_count": len(back),
        "front_dates": front.index.tolist(),
        "back_dates": back.index.tolist(),
        "ohlc_count": ohlc_count,
        "return_count": return_count,
        "true_range_count": tr_count,
        "coverage": {
            "ohlc": ohlc_count / base_count,
            "returns": return_count / base_count,
            "true_range": tr_count / base_count,
        },
        "base_high": base_high,
        "base_low": base_low,
        "base_range": base_range,
        "atr20_percent_prior": atr_percent_prior,
        "adaptive_range_gate": adaptive_range_gate,
        "atr_ratio": atr_ratio,
        "volatility_ratio": volatility_ratio,
        "intraday_range_ratio": intraday_ratio,
        "latest_range": latest_range,
        "latest_range_ratio": latest_range_ratio,
        "contraction_flags": contraction_flags,
        "normalized_slope": normalized_slope,
        "five_return": five_return,
        "five_return_count": int(five_return_series.notna().sum()),
        "three_returns": three_returns.tolist(),
        "three_return_count": len(three_returns),
        "max_three_return": max_three_return,
        "reasons": tuple(reasons),
        "end_date": candidate.index[-1],
    }
    return BaseResult(
        window=window,
        base_high=base_high,
        base_low=base_low,
        base_range=base_range,
        contraction_conditions=contraction_conditions,
        normalized_slope=normalized_slope,
        valid=not reasons,
        end_date=candidate.index[-1],
        diagnostics=diagnostics,
        validity_reasons=tuple(reasons),
    )


def find_longest_base(
    history: pd.DataFrame,
    analysis_date: object,
    rules: BaseRules,
    *,
    expected_market_dates: Iterable[object] | None = None,
) -> BaseResult:
    """Return the first valid candidate in the configured longest-to-shortest order."""
    results: dict[int, BaseResult] = {}
    for window in rules.windows:
        result = evaluate_candidate(
            history, analysis_date, window, rules, expected_market_dates=expected_market_dates
        )
        results[window] = result
        if result.valid:
            return result
    reasons_by_window = {window: result.validity_reasons for window, result in results.items()}
    diagnostics: dict[str, object] = {
        "analysis_date": pd.Timestamp(analysis_date).normalize(),
        "candidates": results,
        "reasons_by_window": reasons_by_window,
    }
    return _empty_result(
        tuple(
            dict.fromkeys(
                reason for result in results.values() for reason in result.validity_reasons
            )
        ),
        diagnostics,
    )


# ---------------------------------------------------------------------------
# Numpy fast-path: StockArrays + evaluate_candidate_np + find_longest_base_np
# ---------------------------------------------------------------------------

def _np_safe_std(arr: np.ndarray) -> float:
    """Sample std (ddof=1) of finite values in arr; returns 0.0 for < 2 values."""
    finite = arr[np.isfinite(arr)]
    if len(finite) < 2:
        return 0.0
    return float(np.std(finite, ddof=1))


def _np_rolling_mean_last(arr: np.ndarray, window: int) -> float:
    """Return the last value of rolling(window, min_periods=window).mean() over arr.

    Returns nan if there are not enough finite-run values."""
    n = len(arr)
    if n < window:
        return float("nan")
    chunk = arr[n - window :]
    if np.any(~np.isfinite(chunk)):
        return float("nan")
    return float(np.mean(chunk))


def _np_rolling_mean_all(arr: np.ndarray, window: int, min_periods: int = 1) -> np.ndarray:
    """Rolling mean with min_periods (partial windows allowed when min_periods=1)."""
    n = len(arr)
    out = np.empty(n)
    for i in range(n):
        start = max(0, i - window + 1)
        chunk = arr[start : i + 1]
        finite = chunk[np.isfinite(chunk)]
        if len(finite) < min_periods:
            out[i] = float("nan")
        else:
            out[i] = float(np.mean(finite))
    return out


def _np_atr20_last(
    arrays: StockArrays,
    market_dates_ns: np.ndarray,
    mkt_end: int,
) -> float:
    """Compute the last ATR-20 value using the 21 market dates ending at mkt_end-1.

    Returns nan if there are not enough history rows."""
    # We need 21 points to get one true-range value that depends on prev close,
    # then a 20-period window of those true-ranges for the ATR.
    need = 21  # 20 TR values, each needs a previous close => 21 market dates
    if mkt_end < need:
        return float("nan")
    # Take the last 21 market dates before point
    segment_dates = market_dates_ns[mkt_end - need : mkt_end]
    n = arrays.dates.shape[0]
    # Map each segment date to arrays index via searchsorted
    idxs = np.searchsorted(arrays.dates, segment_dates, side="left")
    valid = (idxs < n) & (arrays.dates[idxs] == segment_dates)
    adj_high = np.where(valid, arrays.adj_high[np.minimum(idxs, n - 1)], np.nan)
    adj_low = np.where(valid, arrays.adj_low[np.minimum(idxs, n - 1)], np.nan)
    adj_close = np.where(valid, arrays.adj_close[np.minimum(idxs, n - 1)], np.nan)
    # True range for indices 1..20 (index 0 has no prev close in this segment)
    prev_close = adj_close[:-1]
    cur_high = adj_high[1:]
    cur_low = adj_low[1:]
    tr = np.maximum(
        cur_high - cur_low,
        np.maximum(np.abs(cur_high - prev_close), np.abs(cur_low - prev_close)),
    )
    if np.any(~np.isfinite(tr)):
        return float("nan")
    return float(np.mean(tr))


def _np_multi_day_returns_last(close_window: np.ndarray, days: int) -> float:
    """Return the last multi-day return for close_window (length == window).

    Mirrors _multi_day_returns: only valid if all days+1 values in the ending
    window are finite."""
    n = len(close_window)
    if n <= days:
        return float("nan")
    # Last value: close_window[-1] / close_window[-(days+1)] - 1
    chunk = close_window[n - days - 1 :]
    if not np.all(np.isfinite(chunk)):
        return float("nan")
    return float(close_window[-1] / close_window[n - days - 1] - 1.0)


def _np_multi_day_returns_all_valid(close_window: np.ndarray, days: int) -> np.ndarray:
    """Return array of valid multi-day returns across close_window (same semantics as _multi_day_returns).

    Returns 1D array of finite return values (matching length of .dropna() result)."""
    n = len(close_window)
    if n <= days:
        return np.array([], dtype=float)
    cur = close_window[days:]
    prev = close_window[:n - days]
    # A return at position i is valid only when ALL values in close_window[i-days:i+1] are finite.
    # Equivalent: rolling window of size (days+1) is all-finite.
    finite = np.isfinite(close_window).astype(np.int8)
    cum = np.concatenate(([0], np.cumsum(finite)))
    # win_count[i] = number of finite values in [i-days, i] for i in [days, n-1]
    win_count = cum[days + 1 :] - cum[:n - days]
    valid = (win_count == days + 1) & (prev != 0.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        returns = np.where(valid, cur / prev - 1.0, np.nan)
    return returns[valid]


def evaluate_candidate_np(
    arrays: StockArrays,
    point_ns: int,
    market_dates_ns: np.ndarray,
    window: int,
    rules: BaseRules,
) -> BaseResult:
    """Pure-numpy equivalent of evaluate_candidate.

    ``market_dates_ns`` must be a sorted int64 array of nanosecond timestamps
    covering all known trading days (the same dates used as ``expected_market_dates``
    in the pandas path).

    Returns a BaseResult with identical field values to evaluate_candidate.
    """
    anchor_ts = pd.Timestamp(point_ns)  # used only for diagnostics

    # Number of market dates strictly before point
    mkt_end = int(np.searchsorted(market_dates_ns, point_ns, side="left"))
    if mkt_end < window:
        return _empty_result(
            ("INSUFFICIENT_COVERAGE",),
            {
                "analysis_date": anchor_ts,
                "base_count": mkt_end,
                "required_count": window,
            },
        )

    # The candidate window: last `window` market dates before point
    candidate_mkt_dates = market_dates_ns[mkt_end - window : mkt_end]
    base_count = window

    # Map candidate market dates to arrays.dates
    n = arrays.dates.shape[0]
    idxs = np.searchsorted(arrays.dates, candidate_mkt_dates, side="left")
    # Clamp to avoid out-of-bounds on arrays access
    idxs_clamped = np.minimum(idxs, n - 1)
    valid_mask = (idxs < n) & (arrays.dates[idxs_clamped] == candidate_mkt_dates)

    adj_open = np.where(valid_mask, arrays.adj_open[idxs_clamped], np.nan)
    adj_high = np.where(valid_mask, arrays.adj_high[idxs_clamped], np.nan)
    adj_low = np.where(valid_mask, arrays.adj_low[idxs_clamped], np.nan)
    adj_close = np.where(valid_mask, arrays.adj_close[idxs_clamped], np.nan)

    # OHLC validity: all four must be finite
    valid_ohlc = np.isfinite(adj_open) & np.isfinite(adj_high) & np.isfinite(adj_low) & np.isfinite(adj_close)
    ohlc_count = int(valid_ohlc.sum())

    # previous_close for the candidate window: shift(1) over full history (market-date aligned)
    # We need the market date just before candidate_mkt_dates[0]
    prev_mkt_idx = mkt_end - window  # index in market_dates_ns of the date just before window start
    if prev_mkt_idx > 0:
        prev_date_ns = market_dates_ns[prev_mkt_idx - 1]
        pi = int(np.searchsorted(arrays.dates, prev_date_ns, side="left"))
        pi_clamped = min(pi, n - 1)
        if pi < n and arrays.dates[pi_clamped] == prev_date_ns:
            prev_close_base = arrays.adj_close[pi_clamped]
        else:
            prev_close_base = np.nan
    else:
        prev_close_base = np.nan

    previous_close = np.empty(window)
    previous_close[0] = prev_close_base
    previous_close[1:] = adj_close[:-1]

    # returns
    with np.errstate(invalid="ignore", divide="ignore"):
        returns = adj_close / previous_close - 1.0

    valid_returns = np.isfinite(returns)
    return_count = int(valid_returns.sum())

    # True range
    with np.errstate(invalid="ignore"):
        tr = np.maximum(
            adj_high - adj_low,
            np.maximum(np.abs(adj_high - previous_close), np.abs(adj_low - previous_close)),
        )
    valid_tr = np.isfinite(tr)
    tr_count = int(valid_tr.sum())

    # base_high / base_low
    if ohlc_count:
        base_high = float(np.nanmax(adj_high[valid_ohlc]))
        base_low = float(np.nanmin(adj_low[valid_ohlc]))
        base_range = _ratio(base_high - base_low, base_low)
    else:
        base_high = float("nan")
        base_low = float("nan")
        base_range = float("nan")

    # valid_tr_series (used as fallback for ATR20)
    valid_tr_vals = tr[valid_ohlc & valid_tr]

    # intraday
    with np.errstate(invalid="ignore", divide="ignore"):
        intraday = (adj_high - adj_low) / previous_close
    intraday = np.where(np.isfinite(intraday), intraday, np.nan)

    # front/back halves
    half = window // 2
    front_tr = tr[:half]
    back_tr = tr[-half:] if half else tr[0:0]
    front_ret = returns[:half]
    back_ret = returns[-half:] if half else returns[0:0]
    front_intraday = intraday[:half]
    back_intraday = intraday[-half:] if half else intraday[0:0]

    with np.errstate(invalid="ignore"):
        atr_ratio = _ratio(float(np.nanmean(back_tr)), float(np.nanmean(front_tr)))
    volatility_ratio = _ratio(_np_safe_std(back_ret), _np_safe_std(front_ret))
    with np.errstate(invalid="ignore"):
        intraday_ratio = _ratio(float(np.nanmean(back_intraday)), float(np.nanmean(front_intraday)))

    latest_close = adj_close[-5:]
    latest_finite = latest_close[np.isfinite(latest_close)]
    if len(latest_finite):
        latest_range = _ratio(float(np.max(latest_finite) - np.min(latest_finite)), float(np.min(latest_finite)))
    else:
        latest_range = inf
    latest_range_ratio = _ratio(latest_range, base_range)

    # MA20 slope over candidate window using full history rolling(20, min_periods=1)
    # We need the rolling mean for each date in the candidate window.
    # For speed: only need the last `window` values of rolling(20, min_periods=1).mean()
    # over the market-aligned full-history adj_close.
    full_len = mkt_end  # number of market dates before point

    # Get the segment of market-aligned close we need:
    # positions [full_len - window - 19, full_len - 1] -> at most window + 19 values
    ma_look_back = 20
    seg_start = max(0, full_len - window - ma_look_back + 1)
    full_mkt_dates_seg = market_dates_ns[seg_start:full_len]
    seg_idxs = np.searchsorted(arrays.dates, full_mkt_dates_seg, side="left")
    seg_idxs_clamped = np.minimum(seg_idxs, n - 1)
    seg_valid = (seg_idxs < n) & (arrays.dates[seg_idxs_clamped] == full_mkt_dates_seg)
    seg_close = np.where(seg_valid, arrays.adj_close[seg_idxs_clamped], np.nan)
    n_seg = len(seg_close)

    # Vectorized rolling mean using cumsum (min_periods=1, ignoring NaN)
    finite_mask = np.isfinite(seg_close)
    seg_vals = np.where(finite_mask, seg_close, 0.0)
    seg_cnts = finite_mask.astype(float)
    cum_vals = np.concatenate(([0.0], np.cumsum(seg_vals)))
    cum_cnts = np.concatenate(([0.0], np.cumsum(seg_cnts)))

    # End positions for the last `window` entries (in segment-relative indexing)
    end_pos = np.arange(n_seg - window, n_seg) + 1  # 1-based for cumsum
    start_pos = np.maximum(0, end_pos - ma_look_back)
    cnts = cum_cnts[end_pos] - cum_cnts[start_pos]
    vals = cum_vals[end_pos] - cum_vals[start_pos]
    candidate_ma20 = np.where(cnts > 0, vals / cnts, np.nan)

    # Linear slope via least squares (faster than np.polyfit)
    finite_ma20_mask = np.isfinite(candidate_ma20)
    n_ma20 = int(finite_ma20_mask.sum())
    if n_ma20 >= 2:
        x = np.arange(window, dtype=float)[finite_ma20_mask]
        y = candidate_ma20[finite_ma20_mask]
        n_pts = len(x)
        sum_x = float(np.sum(x))
        sum_y = float(np.sum(y))
        sum_xy = float(np.dot(x, y))
        sum_xx = float(np.dot(x, x))
        denom = n_pts * sum_xx - sum_x * sum_x
        if denom != 0.0:
            slope = float((n_pts * sum_xy - sum_x * sum_y) / denom)
        else:
            slope = 0.0
    else:
        slope = 0.0

    ma20_mean = float(np.nanmean(candidate_ma20)) if np.any(finite_ma20_mask) else 0.0
    normalized_slope = _ratio(slope, ma20_mean)

    # Multi-day returns (5-day and 3-day) — vectorized
    five_return = _np_multi_day_returns_last(adj_close, 5)
    three_returns_arr = _np_multi_day_returns_all_valid(adj_close, 3)
    max_three_return = float(np.max(three_returns_arr)) if len(three_returns_arr) else float("nan")

    # Count finite 5-day returns (mirrors five_return_series.notna().sum()) — vectorized
    if window > 5:
        finite_close = np.isfinite(adj_close).astype(np.int8)
        cum5 = np.concatenate(([0], np.cumsum(finite_close)))
        win5 = cum5[6:] - cum5[:window - 5]  # rolling window of size 6
        five_return_series_count = int((win5 == 6).sum())
    else:
        five_return_series_count = 0

    # ATR20 (last value of full_true_range.rolling(20).mean())
    atr20_val = _np_atr20_last(arrays, market_dates_ns, mkt_end)

    # atr_percent_prior
    prev_close_last = previous_close[-1]
    if np.isfinite(atr20_val):
        atr_numerator = atr20_val
    elif len(valid_tr_vals):
        atr_numerator = float(np.mean(valid_tr_vals))
    else:
        atr_numerator = 0.0

    if np.isfinite(prev_close_last):
        atr_denominator = prev_close_last
    else:
        valid_close_ohlc = adj_close[valid_ohlc]
        atr_denominator = float(valid_close_ohlc[-1]) if len(valid_close_ohlc) else 0.0

    atr_percent_prior = _ratio(atr_numerator, atr_denominator)
    adaptive_range_gate = max(rules.max_range, 4.0 * atr_percent_prior)

    # Validity checks
    reasons: list[str] = []
    if (
        ohlc_count / base_count < rules.min_coverage
        or return_count / base_count < rules.min_coverage
        or tr_count / base_count < rules.min_coverage
    ):
        reasons.append("INSUFFICIENT_COVERAGE")
    if not np.isfinite(base_range) or base_range > adaptive_range_gate:
        reasons.append("RANGE_GATE")
    contraction_flags = {
        "atr_ratio": atr_ratio <= rules.max_atr_ratio,
        "volatility_ratio": volatility_ratio <= rules.max_volatility_ratio,
        "intraday_range_ratio": intraday_ratio <= rules.max_intraday_range_ratio,
        "latest_range_ratio": latest_range_ratio < rules.latest_range_ratio,
    }
    contraction_conditions = sum(contraction_flags.values())
    if contraction_conditions < rules.min_contraction_conditions:
        reasons.append("INSUFFICIENT_CONTRACTION")
    if (
        not np.isfinite(atr_ratio)
        or not np.isfinite(volatility_ratio)
        or not np.isfinite(intraday_ratio)
        or not np.isfinite(latest_range_ratio)
    ):
        reasons.append("ZERO_DENOMINATOR")
    if not np.isfinite(normalized_slope) or normalized_slope < rules.min_normalized_slope:
        reasons.append("MA20_SLOPE")
    if not np.isfinite(five_return) or five_return > rules.max_six_day_return:
        reasons.append("FIVE_RETURN_LIMIT")
    if not np.isfinite(max_three_return) or max_three_return > rules.max_three_day_return:
        reasons.append("THREE_RETURN_LIMIT")

    # end_date: the last candidate market date as Timestamp
    end_date_ts = pd.Timestamp(int(candidate_mkt_dates[-1]))

    # Diagnostics (mirrors the pandas version, keeping all keys used by scoring/pivots)
    front_dates_list = [pd.Timestamp(int(d)) for d in candidate_mkt_dates[:half]]
    back_dates_list = [pd.Timestamp(int(d)) for d in candidate_mkt_dates[-half:]] if half else []

    diagnostics: dict[str, object] = {
        "analysis_date": anchor_ts,
        "base_count": base_count,
        "front_count": half,
        "back_count": half,
        "front_dates": front_dates_list,
        "back_dates": back_dates_list,
        "ohlc_count": ohlc_count,
        "return_count": return_count,
        "true_range_count": tr_count,
        "coverage": {
            "ohlc": ohlc_count / base_count,
            "returns": return_count / base_count,
            "true_range": tr_count / base_count,
        },
        "base_high": base_high,
        "base_low": base_low,
        "base_range": base_range,
        "atr20_percent_prior": atr_percent_prior,
        "adaptive_range_gate": adaptive_range_gate,
        "atr_ratio": atr_ratio,
        "volatility_ratio": volatility_ratio,
        "intraday_range_ratio": intraday_ratio,
        "latest_range": latest_range,
        "latest_range_ratio": latest_range_ratio,
        "contraction_flags": contraction_flags,
        "normalized_slope": normalized_slope,
        "five_return": five_return,
        "five_return_count": five_return_series_count,
        "three_returns": three_returns_arr.tolist(),
        "three_return_count": len(three_returns_arr),
        "max_three_return": max_three_return,
        "reasons": tuple(reasons),
        "end_date": end_date_ts,
    }

    return BaseResult(
        window=window,
        base_high=base_high,
        base_low=base_low,
        base_range=base_range,
        contraction_conditions=contraction_conditions,
        normalized_slope=normalized_slope,
        valid=not reasons,
        end_date=end_date_ts,
        diagnostics=diagnostics,
        validity_reasons=tuple(reasons),
    )


def find_longest_base_np(
    arrays: StockArrays,
    point_ns: int,
    market_dates_ns: np.ndarray,
    rules: BaseRules,
) -> BaseResult:
    """Numpy-fast equivalent of find_longest_base.

    ``market_dates_ns`` must be a sorted int64 array of all trading-day timestamps
    in nanoseconds (same as ``calendar.values.astype('int64')``).
    """
    results: dict[int, BaseResult] = {}
    for window in rules.windows:
        result = evaluate_candidate_np(arrays, point_ns, market_dates_ns, window, rules)
        results[window] = result
        if result.valid:
            return result
    reasons_by_window = {w: r.validity_reasons for w, r in results.items()}
    diagnostics: dict[str, object] = {
        "analysis_date": pd.Timestamp(point_ns),
        "candidates": results,
        "reasons_by_window": reasons_by_window,
    }
    return _empty_result(
        tuple(
            dict.fromkeys(
                reason for result in results.values() for reason in result.validity_reasons
            )
        ),
        diagnostics,
    )
