"""Stable, strict schemas for PandaData responses."""

from __future__ import annotations

import pandas as pd

from market_breadth.errors import DataContractError


DAILY_ALIASES = {
    "date": ("date", "trade_date"),
    "symbol": ("symbol", "stock_symbol"),
    "close": ("close",),
    "trade_status": ("trade_status",),
    "name": ("name", "stock_name"),
}


def _rename_aliases(raw: pd.DataFrame, aliases: dict[str, tuple[str, ...]]) -> pd.DataFrame:
    if not isinstance(raw, pd.DataFrame):
        raise DataContractError("PandaData response must be a DataFrame")
    rename: dict[str, str] = {}
    for canonical, sources in aliases.items():
        source = next((candidate for candidate in sources if candidate in raw.columns), None)
        if source is None:
            raise DataContractError(f"missing required field alias for {canonical}")
        rename[source] = canonical
    return raw.rename(columns=rename)


def _normalize_close(values: pd.Series) -> pd.Series:
    normalized = pd.to_numeric(values, errors="coerce")
    invalid = values.notna() & normalized.isna()
    if invalid.any():
        raise DataContractError("close contains nonnumeric values")
    return normalized


def normalize_daily(raw: pd.DataFrame) -> pd.DataFrame:
    renamed = _rename_aliases(raw, DAILY_ALIASES)
    out = renamed[["date", "symbol", "close", "trade_status", "name"]].copy()
    out["date"] = pd.to_datetime(out["date"], errors="raise").dt.strftime("%Y-%m-%d")
    out["close"] = _normalize_close(out["close"])
    # PandaData encodes trade_status as 0=normal, non-zero=suspended.
    # Internally the pipeline uses 1=normal, 0=suspended (builder.py excludes != 1).
    out["trade_status"] = (pd.to_numeric(out["trade_status"], errors="coerce").fillna(-1) == 0).astype(int)
    if out.duplicated(["date", "symbol"]).any():
        raise DataContractError("duplicate daily date+symbol rows")
    return out.sort_values(["symbol", "date"]).reset_index(drop=True)


def normalize_index_daily(raw: pd.DataFrame) -> pd.DataFrame:
    aliases = {"date": ("date", "trade_date"), "symbol": ("symbol", "index_symbol"), "close": ("close",)}
    out = _rename_aliases(raw, aliases)[["date", "symbol", "close"]].copy()
    out["date"] = pd.to_datetime(out["date"], errors="raise").dt.strftime("%Y-%m-%d")
    out["close"] = _normalize_close(out["close"])
    if out.duplicated(["date", "symbol"]).any():
        raise DataContractError("duplicate index daily date+symbol rows")
    return out.sort_values(["symbol", "date"]).reset_index(drop=True)


def normalize_calendar(raw: pd.DataFrame) -> pd.DataFrame:
    aliases = {
        "date": ("date", "cal_date", "trade_date", "nature_date"),
        "is_trading_day": ("is_trading_day", "is_trade"),
    }
    out = _rename_aliases(raw, aliases)[["date", "is_trading_day"]].copy()
    # PandaData may return nature_date as an integer YYYYMMDD.  Passing that
    # directly to pandas is interpreted as nanoseconds since epoch.
    text_dates = out["date"].astype("string")
    numeric_dates = text_dates.str.fullmatch(r"\d{8}")
    parsed = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")
    parsed.loc[numeric_dates] = pd.to_datetime(
        text_dates.loc[numeric_dates], format="%Y%m%d", errors="coerce"
    )
    parsed.loc[~numeric_dates] = pd.to_datetime(
        text_dates.loc[~numeric_dates], errors="coerce"
    )
    if parsed.isna().any():
        raise DataContractError("calendar contains invalid dates")
    out["date"] = parsed.dt.strftime("%Y-%m-%d")
    return out.sort_values("date").reset_index(drop=True)


def normalize_passthrough(raw: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(raw, pd.DataFrame):
        raise DataContractError("PandaData response must be a DataFrame")
    return raw.copy()


__all__ = ["DAILY_ALIASES", "normalize_daily", "normalize_index_daily"]
