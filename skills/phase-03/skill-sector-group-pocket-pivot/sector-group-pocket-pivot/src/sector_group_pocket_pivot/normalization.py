from __future__ import annotations

from typing import Final, cast

import numpy as np
import pandas as pd

from .errors import DataContractError

_KEY_COLUMNS: Final[tuple[str, str]] = ("symbol", "date")
_PRICE_COLUMNS: Final[tuple[str, ...]] = ("open", "high", "low", "close")
_RAW_COLUMNS: Final[tuple[str, ...]] = (
    *_PRICE_COLUMNS,
    "pre_close",
    "volume",
    "amount",
    "trade_status",
    "limit_up",
    "limit_down",
)
_ADJUSTED_COLUMNS: Final[tuple[str, ...]] = _PRICE_COLUMNS
_FACTOR_TOLERANCE: Final[float] = 1.0e-6
_PRICE_ABS_TOLERANCE: Final[float] = 1.0e-10
_PRICE_REL_TOLERANCE: Final[float] = 1.0e-9


def _required_columns(adjusted: bool) -> tuple[str, ...]:
    data_columns = _ADJUSTED_COLUMNS if adjusted else _RAW_COLUMNS
    return (*_KEY_COLUMNS, *data_columns)


def _parse_dates(values: pd.Series) -> pd.Series:
    text = values.astype("string").str.strip()
    compact = text.str.fullmatch(r"\d{8}")
    iso = text.str.fullmatch(r"\d{4}-\d{2}-\d{2}")
    if (~(compact | iso)).any():
        raise DataContractError("date must be YYYY-MM-DD or YYYYMMDD")
    parsed = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]")
    parsed.loc[compact] = pd.to_datetime(text.loc[compact], format="%Y%m%d", errors="coerce")
    parsed.loc[iso] = pd.to_datetime(text.loc[iso], format="%Y-%m-%d", errors="coerce")
    if parsed.isna().any():
        raise DataContractError("date must be YYYY-MM-DD or YYYYMMDD")
    return cast(pd.Series, parsed.dt.normalize())


def _raise_if_invalid_ohlc(frame: pd.DataFrame) -> None:
    prices = frame.loc[:, _PRICE_COLUMNS]
    if prices.isna().any().any() or (prices <= 0).any().any():
        raise DataContractError("OHLC prices must be positive and non-null")
    if (frame["high"] < frame[["open", "close", "low"]].max(axis=1)).any() or (
        frame["low"] > frame[["open", "close", "high"]].min(axis=1)
    ).any():
        raise DataContractError("high/low are inconsistent with OHLC prices")


def normalize_daily(frame: pd.DataFrame, *, adjusted: bool) -> pd.DataFrame:
    """Validate and canonicalize one PandaData daily-bar table."""
    if not isinstance(frame, pd.DataFrame):
        raise DataContractError("daily bars must be a pandas DataFrame")
    required = _required_columns(adjusted)
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise DataContractError(f"missing required columns: {', '.join(missing)}")

    result = frame.copy()
    result["date"] = _parse_dates(result["date"])
    if result.loc[:, [*(_KEY_COLUMNS)]].isna().any().any():
        raise DataContractError("symbol and date must be non-null")
    result["symbol"] = result["symbol"].astype(str)
    if (result["symbol"] == "").any():
        raise DataContractError("symbol must be non-empty")

    numeric_columns = _RAW_COLUMNS if not adjusted else _ADJUSTED_COLUMNS
    for column in numeric_columns:
        result[column] = pd.to_numeric(result[column], errors="coerce").astype(float)
    if result.loc[:, numeric_columns].isna().any().any():
        raise DataContractError("numeric daily-bar fields must be finite and non-null")
    if not np.isfinite(result.loc[:, numeric_columns].to_numpy(dtype=float)).all():
        raise DataContractError("numeric daily-bar fields must be finite and non-null")

    keys = result.loc[:, list(_KEY_COLUMNS)]
    if keys.duplicated().any():
        raise DataContractError("duplicate symbol/date key")
    _raise_if_invalid_ohlc(result)
    if not adjusted:
        raw_prices = ("pre_close", "limit_up", "limit_down")
        if (result.loc[:, raw_prices] <= 0).any().any():
            raise DataContractError("raw reference prices must be positive")
        if (result[["volume", "amount"]] < 0).any().any():
            raise DataContractError("raw liquidity fields must be non-negative")

    return (
        result.loc[:, list(required)]
        .sort_values(list(_KEY_COLUMNS), kind="mergesort")
        .reset_index(drop=True)
    )


def align_bars(
    raw: pd.DataFrame,
    adjusted: pd.DataFrame,
    *,
    factor_tolerance: float = _FACTOR_TOLERANCE,
    price_abs_tolerance: float = _PRICE_ABS_TOLERANCE,
    price_rel_tolerance: float = _PRICE_REL_TOLERANCE,
) -> pd.DataFrame:
    """Join raw liquidity and adjusted prices without mixing their fields.

    Defaults mirror ``config/defaults.yml``; keyword tolerances allow callers with a
    loaded RuleConfig to inject the versioned values without changing this contract.
    """
    raw_required = _required_columns(False)
    adjusted_required = _required_columns(True)
    if any(column not in raw.columns for column in raw_required):
        raise DataContractError("raw bars are not normalized")
    if any(column not in adjusted.columns for column in adjusted_required):
        raise DataContractError("adjusted bars are not normalized")

    try:
        merged = raw.merge(
            adjusted,
            on=list(_KEY_COLUMNS),
            how="outer",
            indicator=True,
            validate="one_to_one",
            suffixes=("_raw", "_adjusted"),
        )
    except pd.errors.MergeError as exc:
        raise DataContractError("duplicate symbol/date key; bars must align one-to-one") from exc
    if (merged["_merge"] != "both").any():
        raise DataContractError("bars must align one-to-one on symbol/date")
    merged = merged.drop(columns=["_merge"])

    factors = pd.DataFrame(
        {
            column: merged[f"{column}_raw"] / merged[f"{column}_adjusted"]
            for column in _PRICE_COLUMNS
        }
    )
    close_factor = factors["close"]
    relative_deviation = factors.sub(close_factor, axis=0).abs().div(close_factor.abs(), axis=0)
    if (relative_deviation.max(axis=1) > factor_tolerance).any():
        raise DataContractError("CORPORATE_ACTION_MISMATCH")

    raw_high = merged[[f"{column}_raw" for column in ("open", "high", "low", "close")]].max(axis=1)
    raw_low = merged[[f"{column}_raw" for column in ("open", "high", "low", "close")]].min(axis=1)
    high_tolerance = price_abs_tolerance + price_rel_tolerance * raw_high.abs()
    low_tolerance = price_abs_tolerance + price_rel_tolerance * raw_low.abs()
    if (merged["limit_up"] < raw_high - high_tolerance).any() or (
        merged["limit_down"] > raw_low + low_tolerance
    ).any():
        raise DataContractError("CORPORATE_ACTION_MISMATCH")

    output = merged.loc[:, [*_KEY_COLUMNS]].copy()
    for column in _PRICE_COLUMNS:
        output[f"adjusted_{column}"] = merged[f"{column}_adjusted"]
        output[f"adjustment_factor_{column}"] = factors[column]
    for column in ("volume", "trade_status", "limit_up", "limit_down", "pre_close"):
        output[f"raw_{column}"] = merged[f"{column}"]
    output["raw_amount"] = merged["amount"]
    output["adjustment_factor"] = factors["close"]
    return output.sort_values(list(_KEY_COLUMNS), kind="mergesort").reset_index(drop=True)


def corporate_action_mismatch_symbols(
    raw: pd.DataFrame,
    adjusted: pd.DataFrame,
    *,
    factor_tolerance: float = _FACTOR_TOLERANCE,
    price_abs_tolerance: float = _PRICE_ABS_TOLERANCE,
    price_rel_tolerance: float = _PRICE_REL_TOLERANCE,
) -> set[str]:
    """Return symbols with any raw/adjusted corporate-action inconsistency."""
    merged = raw.merge(
        adjusted,
        on=list(_KEY_COLUMNS),
        how="inner",
        validate="one_to_one",
        suffixes=("_raw", "_adjusted"),
    )
    factors = pd.DataFrame(
        {
            column: merged[f"{column}_raw"] / merged[f"{column}_adjusted"]
            for column in _PRICE_COLUMNS
        }
    )
    close_factor = factors["close"]
    mismatch = (
        factors.sub(close_factor, axis=0).abs().div(close_factor.abs(), axis=0).max(axis=1)
        > factor_tolerance
    )
    raw_high = merged[[f"{column}_raw" for column in ("open", "high", "low", "close")]].max(axis=1)
    raw_low = merged[[f"{column}_raw" for column in ("open", "high", "low", "close")]].min(axis=1)
    high_tolerance = price_abs_tolerance + price_rel_tolerance * raw_high.abs()
    low_tolerance = price_abs_tolerance + price_rel_tolerance * raw_low.abs()
    mismatch |= merged["limit_up"] < raw_high - high_tolerance
    mismatch |= merged["limit_down"] > raw_low + low_tolerance
    return set(merged.loc[mismatch, "symbol"].astype(str))
