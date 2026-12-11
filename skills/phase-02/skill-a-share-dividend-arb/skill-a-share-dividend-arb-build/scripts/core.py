"""Shared implementation for the A-share cash-dividend event strategy.

All strategy definitions live here.  The command line modules only orchestrate
these functions so that build, validation, testing and backtesting cannot drift.
Prices are raw (unadjusted); cash is added exactly once where the holder is
entitled to the distribution.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from datetime import date as calendar_date
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd


SCHEMA_VERSION = "1.0.0"
DATA_VERSION_PREFIX = "pandadata-cash-dividend"
BENCHMARK_SYMBOL = "000300.SH"
TRAIN_START = "20210101"
TRAIN_END = "20241231"
OOS_START = "20250101"
METHOD_REVISION_CUTOFF = "20260724"
METHOD_FORWARD_START = "20260727"
DEFAULT_RESEARCH_START = "20210101"
DEFAULT_ANNOUNCEMENT_START = "20200101"
DEFAULT_LIQUIDITY_RMB = 20_000_000.0
DEFAULT_HOLDING_DAYS = 5
MAX_HOLDING_DAYS = 20
DEFAULT_SELECTION_THRESHOLD = 0.02
DEFAULT_QUANTILE = 0.80

DATE_COLUMNS = (
    "announcement_date",
    "record_date",
    "ex_date",
    "payment_date",
    "pre_signal_date",
    "pre_entry_date",
    "post_signal_date",
    "post_entry_date",
    "asof_price_date",
    "data_as_of",
)

BASE_REQUIRED_COLUMNS = (
    "event_id",
    "ts_code",
    "announcement_date",
    "record_date",
    "ex_date",
    "div_type",
    "div_cash_gross",
    "round_lot",
    "gross_cash_per_share",
    "event_status",
    "data_as_of",
    "data_version",
    "schema_version",
)


class DividendArbError(RuntimeError):
    """Domain error raised for fail-closed validation and build failures."""


@dataclass(frozen=True)
class CostConfig:
    """Execution and tax assumptions expressed as decimal rates."""

    commission_buy: float = 0.0003
    commission_sell: float = 0.0003
    slippage_buy: float = 0.0005
    slippage_sell: float = 0.0005
    stamp_tax_before_20230828: float = 0.0010
    stamp_tax_from_20230828: float = 0.0005
    dividend_tax_short: float = 0.20
    dividend_tax_medium: float = 0.10
    dividend_tax_long: float = 0.00
    stamp_tax_override: float | None = None
    dividend_tax_override: float | None = None

    def validate(self) -> None:
        for key, value in asdict(self).items():
            if value is None:
                continue
            if not math.isfinite(float(value)) or not 0 <= float(value) < 1:
                raise DividendArbError(f"invalid rate {key}={value!r}")


def normalize_date(value: Any, *, allow_none: bool = True) -> str | None:
    """Return a YYYYMMDD string or None."""

    if value is None or value is pd.NaT:
        if allow_none:
            return None
        raise DividendArbError("date is required")
    try:
        if pd.isna(value):
            if allow_none:
                return None
            raise DividendArbError("date is required")
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if not text:
        if allow_none:
            return None
        raise DividendArbError("date is required")
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    if len(text) == 8 and text.isdigit():
        try:
            calendar_date(int(text[:4]), int(text[4:6]), int(text[6:8]))
        except ValueError as exc:
            raise DividendArbError(f"invalid date: {value!r}") from exc
        return text
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        raise DividendArbError(f"invalid date: {value!r}")
    return parsed.strftime("%Y%m%d")


def date_ts(value: Any) -> pd.Timestamp:
    normalized = normalize_date(value, allow_none=False)
    return pd.Timestamp(normalized)


def normalize_date_series(series: pd.Series) -> pd.Series:
    """Vectorized date normalization for multi-million-row market frames."""

    text = series.astype("string").str.strip().str.replace(
        r"\.0$", "", regex=True
    )
    compact = text.str.replace("-", "", regex=False).str.replace(
        "/", "", regex=False
    )
    valid_compact = compact.str.fullmatch(r"\d{8}") | compact.isna()
    if bool(valid_compact.all()):
        return compact
    parsed = pd.to_datetime(text, errors="coerce")
    invalid = text.notna() & parsed.isna()
    if invalid.any():
        examples = text.loc[invalid].drop_duplicates().head(3).tolist()
        raise DividendArbError(f"invalid dates in market frame: {examples}")
    return parsed.dt.strftime("%Y%m%d").astype("string")


def safe_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def is_true(value: Any) -> bool:
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_json(data: Mapping[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2)


def json_safe(value: Any) -> Any:
    """Convert pandas/numpy values recursively for standards-compliant JSON."""

    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        if pd.isna(value):
            return None
        return pd.Timestamp(value).strftime("%Y%m%d")
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (np.bool_,)):
        return bool(value)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _rename_first(frame: pd.DataFrame, target: str, candidates: Sequence[str]) -> None:
    if target in frame.columns:
        return
    for candidate in candidates:
        if candidate in frame.columns:
            frame.rename(columns={candidate: target}, inplace=True)
            return


def _normalize_frame_dates(frame: pd.DataFrame, columns: Iterable[str]) -> None:
    for column in columns:
        if column in frame.columns:
            frame[column] = frame[column].map(normalize_date)


def prepare_cash_dividends(raw: pd.DataFrame) -> pd.DataFrame:
    """Normalize Pandadata cash-dividend output without changing cash units."""

    frame = raw.copy()
    _rename_first(frame, "ts_code", ("symbol", "code"))
    _rename_first(frame, "payment_date", ("pay_date",))
    _rename_first(frame, "quarter", ("report_period",))
    required = {
        "ts_code",
        "announcement_date",
        "record_date",
        "ex_date",
        "div_cash_gross",
        "round_lot",
    }
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise DividendArbError(f"cash-dividend response missing columns: {missing}")
    if "payment_date" not in frame:
        frame["payment_date"] = pd.NA
    if "quarter" not in frame:
        frame["quarter"] = pd.NA
    _normalize_frame_dates(
        frame, ("announcement_date", "record_date", "ex_date", "payment_date")
    )
    frame["ts_code"] = frame["ts_code"].astype("string").str.strip().str.upper()
    for column in ("div_cash_gross", "round_lot"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["gross_cash_per_share"] = (
        frame["div_cash_gross"] / frame["round_lot"].where(frame["round_lot"] > 0)
    )
    return frame


def prepare_dividend_types(raw: pd.DataFrame) -> pd.DataFrame:
    frame = raw.copy()
    _rename_first(frame, "ts_code", ("symbol", "code"))
    required = {"ts_code", "announcement_date", "ex_date", "div_type"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise DividendArbError(f"dividend response missing columns: {missing}")
    _normalize_frame_dates(frame, ("announcement_date", "ex_date", "effective_date"))
    frame["ts_code"] = frame["ts_code"].astype("string").str.strip().str.upper()
    frame["div_type"] = frame["div_type"].astype("string").str.strip().str.lower()
    return frame


def prepare_daily(raw: pd.DataFrame) -> pd.DataFrame:
    """Normalize raw/unadjusted Pandadata stock daily output."""

    frame = raw.copy()
    _rename_first(frame, "ts_code", ("symbol", "code"))
    required = {
        "ts_code",
        "date",
        "open",
        "close",
        "high",
        "low",
        "pre_close",
        "volume",
        "amount",
    }
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise DividendArbError(f"stock daily response missing columns: {missing}")
    if "trade_status" not in frame:
        frame["trade_status"] = np.nan
    if "limit_up" not in frame:
        frame["limit_up"] = np.nan
    if "limit_down" not in frame:
        frame["limit_down"] = np.nan
    if "name" not in frame:
        frame["name"] = pd.NA
    frame["date"] = normalize_date_series(frame["date"])
    frame["ts_code"] = frame["ts_code"].astype("string").str.strip().str.upper()
    numeric = (
        "open",
        "close",
        "high",
        "low",
        "pre_close",
        "volume",
        "amount",
        "limit_up",
        "limit_down",
        "trade_status",
    )
    for column in numeric:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.sort_values(["ts_code", "date"]).drop_duplicates(
        ["ts_code", "date"], keep="last"
    )
    return frame.reset_index(drop=True)


def prepare_trade_calendar(raw: pd.DataFrame) -> pd.DataFrame:
    frame = raw.copy()
    _rename_first(frame, "date", ("nature_date", "cal_date", "trade_date"))
    if "date" not in frame or "is_trade" not in frame:
        raise DividendArbError("trade calendar requires date/nature_date and is_trade")
    frame["date"] = frame["date"].map(normalize_date)
    frame["is_trade"] = pd.to_numeric(frame["is_trade"], errors="coerce").fillna(0).astype(int)
    frame = frame.sort_values("date").drop_duplicates("date", keep="last")
    return frame.reset_index(drop=True)


def prepare_index_daily(raw: pd.DataFrame) -> pd.DataFrame:
    frame = raw.copy()
    _rename_first(frame, "symbol", ("ts_code", "code"))
    required = {"symbol", "date", "open", "close", "pre_close"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise DividendArbError(f"index daily response missing columns: {missing}")
    frame["date"] = frame["date"].map(normalize_date)
    frame["symbol"] = frame["symbol"].astype("string").str.strip().str.upper()
    for column in ("open", "close", "pre_close", "high", "low", "volume", "amount"):
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame.sort_values(["symbol", "date"]).drop_duplicates(
        ["symbol", "date"], keep="last"
    )


def trading_days(calendar: pd.DataFrame) -> list[str]:
    prepared = prepare_trade_calendar(calendar)
    return prepared.loc[prepared["is_trade"].eq(1), "date"].astype(str).tolist()


def _search_trade_index(days: Sequence[str], value: Any, side: str) -> int:
    if not days:
        raise DividendArbError("empty trading calendar")
    date = normalize_date(value, allow_none=False)
    return int(np.searchsorted(np.asarray(days, dtype=str), date, side=side))


def previous_trade_day(days: Sequence[str], value: Any) -> str | None:
    index = _search_trade_index(days, value, "left") - 1
    return days[index] if index >= 0 else None


def next_trade_day(days: Sequence[str], value: Any, *, inclusive: bool = False) -> str | None:
    index = _search_trade_index(days, value, "left" if inclusive else "right")
    return days[index] if index < len(days) else None


def trade_day_offset(days: Sequence[str], anchor: Any, offset: int) -> str | None:
    anchor_text = normalize_date(anchor, allow_none=False)
    index = _search_trade_index(days, anchor_text, "left")
    if index >= len(days) or days[index] != anchor_text:
        return None
    target = index + int(offset)
    if target < 0 or target >= len(days):
        return None
    return days[target]


def trading_day_distance(days: Sequence[str], start: Any, end: Any) -> int | None:
    start_text = normalize_date(start, allow_none=False)
    end_text = normalize_date(end, allow_none=False)
    first = _search_trade_index(days, start_text, "right")
    last = _search_trade_index(days, end_text, "right")
    if end_text < start_text:
        return -max(0, first - last)
    return max(0, last - first)


def information_available_date(days: Sequence[str], announcement_date: Any) -> str | None:
    """Conservative availability: first trading day strictly after announcement."""

    return next_trade_day(days, announcement_date, inclusive=False)


def is_st_name(value: Any) -> bool:
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    compact = str(value).upper().replace(" ", "")
    return "ST" in compact


def is_a_share_symbol(value: Any) -> bool:
    """Conservative exchange/code whitelist for mainland A shares."""

    text = str(value or "").upper()
    if "." not in text:
        return False
    code, exchange = text.split(".", 1)
    if not code.isdigit() or len(code) != 6:
        return False
    if exchange == "SH":
        return code.startswith(("600", "601", "603", "605", "688", "689"))
    if exchange == "SZ":
        return code.startswith(("000", "001", "002", "003", "300", "301"))
    if exchange == "BJ":
        return code.startswith(("4", "8", "9"))
    return False


def assess_tradability(
    row: Mapping[str, Any] | pd.Series | None, *, side: str
) -> tuple[bool, str | None]:
    """Apply suspension, volume and one-price limit checks."""

    if row is None:
        return False, "missing_daily"
    price = safe_float(row.get("open"))
    if price is None or price <= 0:
        return False, "missing_open"
    status = safe_float(row.get("trade_status"))
    if status is None:
        return False, "missing_trade_status"
    if status != 0:
        return False, "suspended"
    volume = safe_float(row.get("volume"))
    amount = safe_float(row.get("amount"))
    if volume is None or amount is None:
        return False, "missing_trade_activity"
    if volume <= 0 or amount <= 0:
        return False, "no_trade"
    high = safe_float(row.get("high"))
    low = safe_float(row.get("low"))
    if high is None or low is None:
        return False, "missing_price_range"
    if high is not None and low is not None and math.isclose(
        high, low, rel_tol=0, abs_tol=max(1e-8, abs(high) * 1e-8)
    ):
        if side == "buy":
            limit_up = safe_float(row.get("limit_up"))
            if limit_up is None:
                return False, "missing_limit_up"
            if limit_up is not None and price >= limit_up - max(1e-8, abs(limit_up) * 1e-8):
                return False, "one_price_limit_up"
        elif side == "sell":
            limit_down = safe_float(row.get("limit_down"))
            if limit_down is None:
                return False, "missing_limit_down"
            if limit_down is not None and price <= limit_down + max(
                1e-8, abs(limit_down) * 1e-8
            ):
                return False, "one_price_limit_down"
        else:
            raise DividendArbError(f"unknown side: {side}")
    return True, None


class DailyLookup:
    """Efficient point-in-time access to normalized stock daily data."""

    def __init__(self, daily: pd.DataFrame):
        self.frame = prepare_daily(daily)
        self._symbols = self.frame["ts_code"].astype(str).to_numpy(copy=False)
        self._dates = self.frame["date"].astype(str).to_numpy(copy=False)
        self._column_arrays = {
            column: self.frame[column].to_numpy(copy=False)
            for column in self.frame.columns
        }
        self._bounds: dict[str, tuple[int, int]] = {}
        if len(self.frame):
            starts = np.r_[
                0, np.flatnonzero(self._symbols[1:] != self._symbols[:-1]) + 1
            ]
            ends = np.r_[starts[1:], len(self.frame)]
            self._bounds = {
                str(self._symbols[start]): (int(start), int(end))
                for start, end in zip(starts, ends)
            }

    def _record(self, position: int) -> dict[str, Any]:
        return {
            column: values[position]
            for column, values in self._column_arrays.items()
        }

    def _position(
        self, symbol: str, date: str, *, side: str
    ) -> int | None:
        bounds = self._bounds.get(str(symbol))
        if bounds is None:
            return None
        start, end = bounds
        offset = int(np.searchsorted(self._dates[start:end], date, side=side))
        position = start + offset
        if side == "right":
            position -= 1
        if position < start or position >= end:
            return None
        return position

    def row(self, symbol: str, date: Any) -> dict[str, Any] | None:
        normalized = normalize_date(date)
        if normalized is None:
            return None
        position = self._position(str(symbol), normalized, side="left")
        if position is None or self._dates[position] != normalized:
            return None
        return self._record(position)

    def latest(self, symbol: str, cutoff: Any) -> dict[str, Any] | None:
        date = normalize_date(cutoff, allow_none=False)
        position = self._position(str(symbol), date, side="right")
        if position is None:
            return None
        return self._record(position)

    def median_amount(self, symbol: str, cutoff: Any, window: int = 20) -> float | None:
        bounds = self._bounds.get(str(symbol))
        if bounds is None:
            return None
        date = normalize_date(cutoff, allow_none=False)
        start, end = bounds
        index = start + int(
            np.searchsorted(self._dates[start:end], date, side="right")
        )
        values = pd.to_numeric(
            self.frame.iloc[max(start, index - window) : index]["amount"],
            errors="coerce",
        )
        values = values[np.isfinite(values) & (values > 0)]
        if len(values) != window:
            return None
        return float(values.median())


def _join_reasons(reasons: Iterable[str | None]) -> str | None:
    unique: list[str] = []
    for reason in reasons:
        if reason and reason not in unique:
            unique.append(reason)
    return ";".join(unique) if unique else None


def _base_events(cash_raw: pd.DataFrame, dividend_raw: pd.DataFrame) -> pd.DataFrame:
    cash = prepare_cash_dividends(cash_raw)
    dividends = prepare_dividend_types(dividend_raw)
    keys = ["ts_code", "announcement_date", "ex_date"]
    pure = dividends.loc[dividends["div_type"].eq("cash only"), keys + ["div_type"]].copy()
    match_counts = pure.groupby(keys, dropna=False).size().rename("_pure_match_count")
    pure_unique = pure.drop_duplicates(keys, keep="first")
    events = cash.merge(pure_unique, on=keys, how="left")
    events = events.merge(match_counts.reset_index(), on=keys, how="left")
    events["_pure_match_count"] = events["_pure_match_count"].fillna(0).astype(int)
    events["div_type"] = events["div_type"].fillna("unmatched")
    events["event_id"] = (
        events["ts_code"].astype(str)
        + "|"
        + events["announcement_date"].fillna("").astype(str)
        + "|"
        + events["record_date"].fillna("").astype(str)
        + "|"
        + events["ex_date"].fillna("").astype(str)
    )
    duplicated = events["event_id"].duplicated(keep=False)
    events["_duplicate_event_id"] = duplicated
    if duplicated.any():
        events = events.sort_values("event_id").drop_duplicates("event_id", keep="first")
        events["_duplicate_event_id"] = events["_duplicate_event_id"].fillna(False)
    return events.reset_index(drop=True)


def _mode_features(
    *,
    mode: str,
    symbol: str,
    cash_per_share: float | None,
    announcement_date: str | None,
    signal_date: str | None,
    entry_date: str | None,
    as_of: str,
    days: Sequence[str],
    lookup: DailyLookup,
    costs: CostConfig,
    min_liquidity: float,
    base_reason: str | None,
) -> dict[str, Any]:
    prefix = "pre" if mode == "pre" else "post"
    signal_is_future = bool(signal_date and signal_date > as_of)
    signal_row = (
        lookup.row(symbol, signal_date)
        if signal_date and not signal_is_future
        else None
    )
    # Upcoming events are screened only with information available at data_as_of.
    # Their actual signal price remains null until that future close exists.
    feature_row = lookup.latest(symbol, as_of) if signal_is_future else signal_row
    entry_row = lookup.row(symbol, entry_date) if entry_date and entry_date <= as_of else None
    signal_close = safe_float(signal_row.get("close")) if signal_row else None
    feature_close = safe_float(feature_row.get("close")) if feature_row else None
    feature_cutoff = as_of if signal_is_future else signal_date
    median_amount = (
        lookup.median_amount(symbol, feature_cutoff, 20) if feature_cutoff else None
    )
    availability = (
        information_available_date(days, announcement_date) if announcement_date else None
    )
    reasons: list[str | None] = [base_reason]
    if not signal_date or not entry_date:
        reasons.append("calendar_alignment_failed")
    if signal_date and not signal_is_future and signal_row is None:
        reasons.append("missing_signal_daily")
    decision_cutoff = (
        min(signal_date, as_of) if signal_date is not None else None
    )
    if (
        availability is None
        or decision_cutoff is None
        or availability > decision_cutoff
    ):
        reasons.append("announcement_not_available_at_signal")
    name = feature_row.get("name") if feature_row else None
    if is_st_name(name):
        reasons.append("st_stock")
    if median_amount is None:
        reasons.append("missing_liquidity_history")
    elif median_amount < min_liquidity:
        reasons.append("low_liquidity")
    entry_tradable: bool | None
    entry_reason: str | None
    if entry_date and entry_date > as_of:
        entry_tradable, entry_reason = None, None
    else:
        entry_tradable, entry_reason = assess_tradability(entry_row, side="buy")
        if not entry_tradable:
            reasons.append(f"entry_{entry_reason}")
    entry_open = safe_float(entry_row.get("open")) if entry_row else None
    entry_close = safe_float(entry_row.get("close")) if entry_row else None
    gross_yield = (
        cash_per_share / feature_close
        if cash_per_share is not None and feature_close is not None and feature_close > 0
        else None
    )
    default_tax = costs.dividend_tax_short if mode == "pre" else 0.0
    net_yield = gross_yield * (1 - default_tax) if gross_yield is not None else None
    reason = _join_reasons(reasons)
    return {
        f"{prefix}_signal_date": signal_date,
        f"{prefix}_signal_close": signal_close,
        f"{prefix}_estimated_gross_yield": gross_yield,
        f"{prefix}_estimated_net_yield": net_yield,
        f"{prefix}_median_amount_20d": median_amount,
        f"{prefix}_entry_date": entry_date,
        f"{prefix}_entry_open": entry_open,
        f"{prefix}_entry_close": entry_close,
        f"{prefix}_entry_tradable": entry_tradable,
        f"{prefix}_eligible": reason is None,
        f"{prefix}_reason": reason,
        f"{prefix}_information_available_date": availability,
        f"{prefix}_default_rule": False,
    }


def construct_event_database(
    cash_raw: pd.DataFrame,
    dividend_raw: pd.DataFrame,
    daily_raw: pd.DataFrame,
    calendar_raw: pd.DataFrame,
    *,
    as_of: Any,
    research_start: Any = DEFAULT_RESEARCH_START,
    costs: CostConfig | None = None,
    min_liquidity: float = DEFAULT_LIQUIDITY_RMB,
    update_time: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Build the one-row-per-cash-event wide event database."""

    costs = costs or CostConfig()
    costs.validate()
    as_of_text = normalize_date(as_of, allow_none=False)
    start_text = normalize_date(research_start, allow_none=False)
    calendar = prepare_trade_calendar(calendar_raw)
    days = trading_days(calendar)
    if not days:
        raise DividendArbError("no trading days returned")
    lookup = DailyLookup(daily_raw)
    events = _base_events(cash_raw, dividend_raw)
    events = events.loc[events["ex_date"].fillna("").ge(start_text)].copy()
    built: list[dict[str, Any]] = []
    update = update_time or pd.Timestamp.now(tz="Asia/Shanghai")
    version = f"{DATA_VERSION_PREFIX}-{as_of_text}"

    for source in events.to_dict("records"):
        symbol = str(source.get("ts_code"))
        announcement = normalize_date(source.get("announcement_date"))
        record = normalize_date(source.get("record_date"))
        ex_date = normalize_date(source.get("ex_date"))
        payment = normalize_date(source.get("payment_date"))
        cash_per_share = safe_float(source.get("gross_cash_per_share"))
        base_reasons: list[str | None] = []
        if not is_a_share_symbol(symbol):
            base_reasons.append("not_a_share")
        if int(source.get("_pure_match_count") or 0) != 1:
            base_reasons.append("cash_only_match_not_unique")
        if bool(source.get("_duplicate_event_id")):
            base_reasons.append("duplicate_event_id_collapsed")
        gross_cash = safe_float(source.get("div_cash_gross"))
        round_lot = safe_float(source.get("round_lot"))
        if gross_cash is None or gross_cash <= 0:
            base_reasons.append("invalid_cash_amount")
        if round_lot is None or round_lot <= 0:
            base_reasons.append("invalid_round_lot")
        if not all((announcement, record, ex_date)):
            base_reasons.append("missing_key_date")
        elif not (announcement <= record < ex_date):
            base_reasons.append("invalid_date_order")
        if record and record not in days:
            base_reasons.append("record_date_not_trading_day")
        if ex_date and ex_date not in days:
            base_reasons.append("ex_date_not_trading_day")
        base_reason = _join_reasons(base_reasons)

        pre_signal = previous_trade_day(days, record) if record else None
        pre_entry = record
        post_signal = previous_trade_day(days, ex_date) if ex_date else None
        post_entry = ex_date
        current = lookup.latest(symbol, as_of_text)
        asof_price_date = normalize_date(current.get("date")) if current else None
        asof_close = safe_float(current.get("close")) if current else None
        asof_amount = lookup.median_amount(symbol, as_of_text, 20)
        asof_gross = (
            cash_per_share / asof_close
            if cash_per_share is not None and asof_close is not None and asof_close > 0
            else None
        )
        asof_net = (
            asof_gross * (1 - costs.dividend_tax_short)
            if asof_gross is not None
            else None
        )

        row: dict[str, Any] = {
            "event_id": source.get("event_id"),
            "ts_code": symbol,
            "stock_name": current.get("name") if current else pd.NA,
            "announcement_date": announcement,
            "record_date": record,
            "ex_date": ex_date,
            "payment_date": payment,
            "quarter": source.get("quarter"),
            "div_type": (
                "cash only" if int(source.get("_pure_match_count") or 0) == 1 else "unmatched"
            ),
            "div_cash_gross": gross_cash,
            "round_lot": round_lot,
            "gross_cash_per_share": cash_per_share,
            "event_rejection_reason": base_reason,
            "asof_price_date": asof_price_date,
            "asof_close": asof_close,
            "asof_median_amount_20d": asof_amount,
            "asof_gross_yield": asof_gross,
            "asof_net_yield": asof_net,
            "data_as_of": as_of_text,
            "data_version": version,
            "schema_version": SCHEMA_VERSION,
            "update_time": update.isoformat(),
        }
        row.update(
            _mode_features(
                mode="pre",
                symbol=symbol,
                cash_per_share=cash_per_share,
                announcement_date=announcement,
                signal_date=pre_signal,
                entry_date=pre_entry,
                as_of=as_of_text,
                days=days,
                lookup=lookup,
                costs=costs,
                min_liquidity=min_liquidity,
                base_reason=base_reason,
            )
        )
        row.update(
            _mode_features(
                mode="post",
                symbol=symbol,
                cash_per_share=cash_per_share,
                announcement_date=announcement,
                signal_date=post_signal,
                entry_date=post_entry,
                as_of=as_of_text,
                days=days,
                lookup=lookup,
                costs=costs,
                min_liquidity=min_liquidity,
                base_reason=base_reason,
            )
        )
        for offset in range(MAX_HOLDING_DAYS + 1):
            suffix = f"d{offset:02d}"
            path_date = trade_day_offset(days, ex_date, offset) if ex_date else None
            path_row = (
                lookup.row(symbol, path_date)
                if path_date and path_date <= as_of_text
                else None
            )
            row[f"path_date_{suffix}"] = path_date
            row[f"path_open_{suffix}"] = safe_float(path_row.get("open")) if path_row else None
            row[f"path_close_{suffix}"] = safe_float(path_row.get("close")) if path_row else None
            if path_date and path_date <= as_of_text:
                tradable, reason = assess_tradability(path_row, side="sell")
                row[f"path_tradable_{suffix}"] = tradable
                row[f"path_reason_{suffix}"] = reason
            else:
                row[f"path_tradable_{suffix}"] = None
                row[f"path_reason_{suffix}"] = None

        d20 = row.get("path_date_d20")
        earliest_entry = min(
            [value for value in (pre_entry, post_entry) if value is not None],
            default=None,
        )
        if base_reason:
            status = "invalid"
        elif earliest_entry and earliest_entry > as_of_text:
            status = "upcoming"
        elif d20 and d20 <= as_of_text:
            status = "matured"
        else:
            status = "active"
        row["event_status"] = status
        built.append(row)

    result = pd.DataFrame(built)
    if result.empty:
        raise DividendArbError("no events in requested research range")
    return result.sort_values(["ex_date", "ts_code", "event_id"]).reset_index(drop=True)


def learn_default_thresholds(
    events: pd.DataFrame,
    *,
    quantile: float = DEFAULT_QUANTILE,
    train_start: Any = TRAIN_START,
    train_end: Any = TRAIN_END,
) -> dict[str, float]:
    if not 0 < quantile < 1:
        raise DividendArbError("quantile must be between zero and one")
    start = normalize_date(train_start, allow_none=False)
    end = normalize_date(train_end, allow_none=False)
    mask = events["ex_date"].between(start, end)
    thresholds: dict[str, float] = {}
    for mode, field in (
        ("pre", "pre_estimated_net_yield"),
        ("post", "post_estimated_gross_yield"),
    ):
        eligible = events[f"{mode}_eligible"].map(is_true)
        values = pd.to_numeric(events.loc[mask & eligible, field], errors="coerce").dropna()
        values = values[np.isfinite(values)]
        if values.empty:
            raise DividendArbError(f"no eligible training observations for {mode}")
        thresholds[mode] = float(values.quantile(quantile))
    return thresholds


def apply_default_thresholds(
    events: pd.DataFrame, thresholds: Mapping[str, float]
) -> pd.DataFrame:
    result = events.copy()
    for mode, field in (
        ("pre", "pre_estimated_net_yield"),
        ("post", "post_estimated_gross_yield"),
    ):
        if mode not in thresholds:
            raise DividendArbError(f"missing threshold for {mode}")
        values = pd.to_numeric(result[field], errors="coerce")
        result[f"{mode}_default_rule"] = (
            result[f"{mode}_eligible"].map(is_true)
            & values.ge(float(thresholds[mode]))
        )
    return result


def dividend_tax_rate(
    entry_date: Any, exit_date: Any, costs: CostConfig | None = None
) -> float:
    costs = costs or CostConfig()
    if costs.dividend_tax_override is not None:
        return float(costs.dividend_tax_override)
    entry = date_ts(entry_date)
    exit_ = date_ts(exit_date)
    if exit_ < entry:
        raise DividendArbError("exit precedes entry")
    if exit_ <= entry + pd.DateOffset(months=1):
        return costs.dividend_tax_short
    if exit_ <= entry + pd.DateOffset(years=1):
        return costs.dividend_tax_medium
    return costs.dividend_tax_long


def stamp_tax_rate(exit_date: Any, costs: CostConfig | None = None) -> float:
    costs = costs or CostConfig()
    if costs.stamp_tax_override is not None:
        return float(costs.stamp_tax_override)
    return (
        costs.stamp_tax_before_20230828
        if normalize_date(exit_date, allow_none=False) < "20230828"
        else costs.stamp_tax_from_20230828
    )


def resolve_exit(
    event: Mapping[str, Any] | pd.Series,
    *,
    mode: str,
    holding_days: int,
    allow_delayed: bool = True,
) -> dict[str, Any] | None:
    if mode not in {"pre", "post"}:
        raise DividendArbError(f"unknown mode: {mode}")
    minimum = 0 if mode == "pre" else 1
    if not minimum <= int(holding_days) <= MAX_HOLDING_DAYS:
        raise DividendArbError(
            f"{mode} holding_days must be between {minimum} and {MAX_HOLDING_DAYS}"
        )
    last = MAX_HOLDING_DAYS if allow_delayed else int(holding_days)
    for offset in range(int(holding_days), last + 1):
        suffix = f"d{offset:02d}"
        date = normalize_date(event.get(f"path_date_{suffix}"))
        price = safe_float(event.get(f"path_open_{suffix}"))
        tradable_value = event.get(f"path_tradable_{suffix}")
        if date and price is not None and is_true(tradable_value):
            return {
                "exit_date": date,
                "exit_price": price,
                "requested_holding_days": int(holding_days),
                "actual_holding_days": offset,
                "exit_delay_days": offset - int(holding_days),
                "exit_reason": event.get(f"path_reason_{suffix}"),
            }
    return None


def calculate_event_return(
    event: Mapping[str, Any] | pd.Series,
    *,
    mode: str,
    holding_days: int = DEFAULT_HOLDING_DAYS,
    costs: CostConfig | None = None,
    allow_delayed: bool = True,
) -> dict[str, Any] | None:
    """Calculate gross and net terminal returns from raw prices."""

    costs = costs or CostConfig()
    costs.validate()
    if mode not in {"pre", "post"}:
        raise DividendArbError(f"unknown mode: {mode}")
    entry_price = safe_float(event.get(f"{mode}_entry_open"))
    entry_date = normalize_date(event.get(f"{mode}_entry_date"))
    if entry_price is None or entry_price <= 0 or entry_date is None:
        return None
    exit_info = resolve_exit(
        event, mode=mode, holding_days=holding_days, allow_delayed=allow_delayed
    )
    if exit_info is None:
        return None
    exit_price = float(exit_info["exit_price"])
    gross_cash = (
        safe_float(event.get("gross_cash_per_share")) or 0.0
        if mode == "pre"
        else 0.0
    )
    tax_rate = (
        dividend_tax_rate(entry_date, exit_info["exit_date"], costs)
        if mode == "pre"
        else 0.0
    )
    after_tax_cash = gross_cash * (1 - tax_rate)
    initial_cash = entry_price * (1 + costs.commission_buy + costs.slippage_buy)
    terminal_cash = (
        exit_price
        * (
            1
            - costs.commission_sell
            - costs.slippage_sell
            - stamp_tax_rate(exit_info["exit_date"], costs)
        )
        + after_tax_cash
    )
    gross_return = (exit_price + gross_cash) / entry_price - 1
    tax_adjusted_before_trading_cost_return = (
        exit_price + after_tax_cash
    ) / entry_price - 1
    net_return = terminal_cash / initial_cash - 1
    result = {
        "event_id": event.get("event_id"),
        "ts_code": event.get("ts_code"),
        "mode": mode,
        "entry_date": entry_date,
        "entry_price": entry_price,
        **exit_info,
        "gross_cash_per_share": gross_cash,
        "after_tax_cash_per_share": after_tax_cash,
        "dividend_tax_rate": tax_rate,
        "stamp_tax_rate": stamp_tax_rate(exit_info["exit_date"], costs),
        "gross_return": float(gross_return),
        "tax_adjusted_before_trading_cost_return": float(
            tax_adjusted_before_trading_cost_return
        ),
        "net_return": float(net_return),
        "transaction_cost_drag": float(gross_return - net_return),
        "dividend_tax_drag": float(
            gross_return - tax_adjusted_before_trading_cost_return
        ),
        "trading_cost_drag": float(
            tax_adjusted_before_trading_cost_return - net_return
        ),
        "calendar_holding_days": int((date_ts(exit_info["exit_date"]) - date_ts(entry_date)).days),
    }
    return result


def event_return_frame(
    events: pd.DataFrame,
    *,
    mode: str,
    holding_days: int,
    costs: CostConfig | None = None,
    eligible_only: bool = True,
    selected_only: bool = False,
    min_yield: float | None = None,
    start_date: Any | None = None,
    end_date: Any | None = None,
) -> pd.DataFrame:
    frame = events.copy()
    if start_date is not None:
        frame = frame.loc[
            frame["ex_date"].ge(normalize_date(start_date, allow_none=False))
        ]
    if end_date is not None:
        frame = frame.loc[
            frame["ex_date"].le(normalize_date(end_date, allow_none=False))
        ]
    if eligible_only:
        frame = frame.loc[frame[f"{mode}_eligible"].map(is_true)]
    if selected_only:
        frame = frame.loc[frame[f"{mode}_default_rule"].map(is_true)]
    if min_yield is not None:
        field = (
            "pre_estimated_net_yield"
            if mode == "pre"
            else "post_estimated_gross_yield"
        )
        frame = frame.loc[pd.to_numeric(frame[field], errors="coerce").ge(min_yield)]
    requested_suffix = f"d{int(holding_days):02d}"
    observable = (
        frame[f"{mode}_entry_date"].astype("string").notna()
        & frame["data_as_of"].astype("string").notna()
        & frame[f"{mode}_entry_date"].astype("string").le(
            frame["data_as_of"].astype("string")
        )
        & frame[f"path_date_{requested_suffix}"].astype("string").notna()
        & frame[f"path_date_{requested_suffix}"].astype("string").le(
            frame["data_as_of"].astype("string")
        )
    )
    frame = frame.loc[observable]
    records: list[dict[str, Any]] = []
    for event in frame.to_dict("records"):
        result = calculate_event_return(
            event, mode=mode, holding_days=holding_days, costs=costs
        )
        if result is not None:
            result["ex_date"] = event.get("ex_date")
            ex_date = str(event.get("ex_date"))
            result["sample"] = (
                "rule_period"
                if TRAIN_START <= ex_date <= TRAIN_END
                else "method_revision_backtest"
                if OOS_START <= ex_date <= METHOD_REVISION_CUTOFF
                else "forward"
                if ex_date >= METHOD_FORWARD_START
                else "pre_rule_period"
            )
            records.append(result)
    return pd.DataFrame(records)


def bootstrap_mean_ci(
    values: Sequence[float],
    *,
    confidence: float = 0.95,
    iterations: int = 2_000,
    seed: int = 20260726,
) -> tuple[float | None, float | None]:
    array = np.asarray(values, dtype=float)
    array = array[np.isfinite(array)]
    if array.size == 0:
        return None, None
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, array.size, size=(iterations, array.size))
    means = array[indices].mean(axis=1)
    alpha = (1 - confidence) / 2
    return float(np.quantile(means, alpha)), float(np.quantile(means, 1 - alpha))


def summarize_returns(
    values: Sequence[float], *, seed: int = 20260726
) -> dict[str, Any]:
    array = np.asarray(values, dtype=float)
    array = array[np.isfinite(array)]
    if array.size == 0:
        return {
            "sample_count": 0,
            "mean": None,
            "median": None,
            "std": None,
            "win_rate": None,
            "q05": None,
            "q25": None,
            "q75": None,
            "q95": None,
            "max_loss": None,
            "max_gain": None,
            "mean_ci95_low": None,
            "mean_ci95_high": None,
        }
    low, high = bootstrap_mean_ci(array, seed=seed)
    return {
        "sample_count": int(array.size),
        "mean": float(array.mean()),
        "median": float(np.median(array)),
        "std": float(array.std(ddof=1)) if array.size > 1 else 0.0,
        "win_rate": float((array > 0).mean()),
        "q05": float(np.quantile(array, 0.05)),
        "q25": float(np.quantile(array, 0.25)),
        "q75": float(np.quantile(array, 0.75)),
        "q95": float(np.quantile(array, 0.95)),
        "max_loss": float(array.min()),
        "max_gain": float(array.max()),
        "mean_ci95_low": low,
        "mean_ci95_high": high,
    }


class PandadataClient:
    """Thin authenticated adapter with chunking and bounded retries."""

    def __init__(
        self,
        *,
        username_env: str = "PANDA_DATA_USERNAME",
        password_env: str = "PANDA_DATA_PASSWORD",
        retries: int = 3,
        retry_wait: float = 1.0,
    ):
        username = os.getenv(username_env)
        password = os.getenv(password_env)
        if not username or not password:
            raise DividendArbError(
                f"missing credentials: set {username_env} and {password_env}"
            )
        try:
            import panda_data
        except ImportError as exc:
            raise DividendArbError(
                "panda-data is required for the development build"
            ) from exc
        self.api = panda_data
        self.retries = max(1, int(retries))
        self.retry_wait = max(0.0, float(retry_wait))
        self._call(self.api.init_token, username, password)

    def _call(self, function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        error: Exception | None = None
        for attempt in range(self.retries):
            try:
                return function(*args, **kwargs)
            except Exception as exc:  # third-party client exposes several error types
                error = exc
                if attempt + 1 < self.retries:
                    time.sleep(self.retry_wait * (2**attempt))
        raise DividendArbError(
            f"Pandadata call {getattr(function, '__name__', function)!s} failed: {error}"
        ) from error

    @staticmethod
    def _year_ranges(start_date: Any, end_date: Any) -> list[tuple[str, str]]:
        start = date_ts(start_date)
        end = date_ts(end_date)
        if end < start:
            raise DividendArbError("end_date precedes start_date")
        ranges: list[tuple[str, str]] = []
        for year in range(start.year, end.year + 1):
            left = max(start, pd.Timestamp(year=year, month=1, day=1))
            right = min(end, pd.Timestamp(year=year, month=12, day=31))
            ranges.append((left.strftime("%Y%m%d"), right.strftime("%Y%m%d")))
        return ranges

    def _yearly(
        self, function: Callable[..., pd.DataFrame], start_date: Any, end_date: Any, **kwargs: Any
    ) -> pd.DataFrame:
        frames = [
            self._call(function, start_date=start, end_date=end, **kwargs)
            for start, end in self._year_ranges(start_date, end_date)
        ]
        nonempty = [frame for frame in frames if frame is not None and not frame.empty]
        return pd.concat(nonempty, ignore_index=True) if nonempty else pd.DataFrame()

    def cash_dividends(self, start_date: Any, end_date: Any) -> pd.DataFrame:
        return self._yearly(
            self.api.get_stock_cash_dividend, start_date, end_date, market="cn"
        )

    def dividend_types(self, start_date: Any, end_date: Any) -> pd.DataFrame:
        return self._yearly(
            self.api.get_stock_dividend, start_date, end_date, market="cn"
        )

    def trade_calendar(self, start_date: Any, end_date: Any) -> pd.DataFrame:
        return self._yearly(
            self.api.get_trade_cal, start_date, end_date, exchange="SH"
        )

    def index_daily(
        self, symbol: str, start_date: Any, end_date: Any
    ) -> pd.DataFrame:
        return self._yearly(
            self.api.get_index_daily, start_date, end_date, symbol=symbol
        )

    def stock_daily(
        self,
        symbols: Sequence[str],
        start_date: Any,
        end_date: Any,
        *,
        batch_size: int = 100,
    ) -> pd.DataFrame:
        unique = sorted({str(symbol).upper() for symbol in symbols if symbol})
        if not unique:
            return pd.DataFrame()
        batch_size = max(1, int(batch_size))
        frames: list[pd.DataFrame] = []
        for start, end in self._year_ranges(start_date, end_date):
            for index in range(0, len(unique), batch_size):
                batch = unique[index : index + batch_size]
                frame = self._call(
                    self.api.get_stock_daily,
                    symbol=batch,
                    start_date=start,
                    end_date=end,
                    st=True,
                )
                if frame is not None and not frame.empty:
                    frames.append(frame)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def build_benchmark_table(
    calendar_raw: pd.DataFrame,
    index_raw: pd.DataFrame,
    *,
    symbol: str = BENCHMARK_SYMBOL,
) -> pd.DataFrame:
    calendar = prepare_trade_calendar(calendar_raw)
    calendar = calendar.loc[calendar["is_trade"].eq(1), ["date", "is_trade"]]
    index = prepare_index_daily(index_raw)
    index = index.loc[index["symbol"].eq(symbol)].copy()
    result = calendar.merge(index, on="date", how="left")
    result["symbol"] = result["symbol"].fillna(symbol)
    columns = ["date", "is_trade", "symbol"] + [
        column
        for column in ("open", "close", "pre_close", "high", "low", "volume", "amount")
        if column in result
    ]
    return result[columns].sort_values("date").reset_index(drop=True)
