"""Point-in-time stock and index universe membership builders."""

from __future__ import annotations

import re
import warnings
from collections.abc import Mapping, Sequence
from numbers import Number

import numpy as np
import pandas as pd

from market_breadth.errors import DataContractError


MEMBERSHIP_COLUMNS = [
    "date",
    "universe",
    "symbol",
    "included",
    "exclusion_reason",
    "source",
    "snapshot_date",
]
INDEX_UNIVERSES = frozenset({"hs300", "zz500", "chinext", "star50"})


def _as_iso(values: pd.Series, label: str, *, allow_null: bool = False) -> pd.Series:
    non_null = values.loc[values.notna()]
    if non_null.map(lambda value: isinstance(value, Number) and not isinstance(value, bool)).any():
        raise DataContractError(f"{label} must contain valid dates")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            parsed = pd.to_datetime(values, errors="coerce", format="mixed")
    except (TypeError, ValueError) as exc:
        raise DataContractError(f"{label} must contain valid dates") from exc
    invalid = parsed.isna() if not allow_null else parsed.isna() & values.notna()
    if invalid.any():
        raise DataContractError(f"{label} must contain valid dates")
    if isinstance(parsed.dtype, pd.DatetimeTZDtype) or parsed.dtype == object:
        aware = parsed.loc[parsed.notna()].map(
            lambda value: getattr(value, "tzinfo", None) is not None
        )
        if aware.any():
            raise DataContractError(f"{label} must contain valid dates")
    try:
        return parsed.dt.strftime("%Y-%m-%d")
    except (AttributeError, TypeError, ValueError) as exc:
        raise DataContractError(f"{label} must contain valid dates") from exc


def _validated_date_column(frame: pd.DataFrame, label: str) -> pd.Series:
    return _as_iso(frame["date"], f"{label} date")


def _active_as_of(details: pd.DataFrame, date: str) -> pd.Series:
    listed = details["list_date"].le(date)
    not_delisted = details["delist_date"].isna() | details["delist_date"].gt(date)
    return listed & not_delisted


def _risk_warning(name: object) -> bool:
    normalized = re.sub(r"[\s　]+", "", str(name or "")).upper()
    return (
        normalized.startswith("ST")
        or normalized.startswith("*ST")
        or "风险警示" in normalized
        or "退市整理" in normalized
    )


def _exclusion_reason(row: pd.Series, min_listing_days: int) -> str:
    if not row["in_trade_list"]:
        return "not_trade_listed"
    if not row["active_as_of"]:
        return "not_active_as_of"
    if row["risk_warning"]:
        return "risk_warning"
    if row["trade_status"] != 1:
        return "suspended"
    if row["listing_trading_days"] < min_listing_days:
        return "listing_age"
    return ""


def build_all_a_membership(
    date: str,
    trade_list: pd.DataFrame,
    daily: pd.DataFrame,
    details: pd.DataFrame,
    trading_days: pd.DataFrame,
    min_listing_days: int,
) -> pd.DataFrame:
    """Build auditable all-A eligibility for one analysis date.

    Thin wrapper over :func:`build_all_a_membership_range` for the single-date
    case so callers and tests keep an unchanged signature; the batch path does
    the vectorized work.
    """
    analysis_date = _as_iso(pd.Series([date]), "analysis date").iloc[0]
    return build_all_a_membership_range(
        [analysis_date],
        {analysis_date: trade_list},
        daily,
        details,
        trading_days,
        min_listing_days,
    )


def build_all_a_membership_range(
    dates: Sequence[str],
    trade_lists: Mapping[str, pd.DataFrame],
    daily: pd.DataFrame,
    details: pd.DataFrame,
    trading_days: pd.DataFrame,
    min_listing_days: int,
) -> pd.DataFrame:
    """Build all-A eligibility for many analysis dates in one vectorized pass.

    Replaces the per-date ``.iterrows()`` loop (which recomputed listing age for
    every stock on every day) with a single cross join of details × dates and
    array-wide exclusion logic.  Output is byte-for-byte identical to calling
    :func:`build_all_a_membership` once per date and concatenating.
    """
    required = {
        "daily": {"date", "symbol", "trade_status", "name"},
        "details": {"symbol", "list_date", "delist_date", "name"},
        "trading_days": {"date"},
    }
    frames = {"daily": daily, "details": details, "trading_days": trading_days}
    for label, frame in frames.items():
        if not isinstance(frame, pd.DataFrame) or not required[label].issubset(frame.columns):
            raise DataContractError(f"{label} missing required columns: {sorted(required[label])}")

    analysis_dates = list(_as_iso(pd.Series(list(dates)), "analysis date"))

    # Normalize details once (shared across all dates).
    detail = details.copy()
    detail["symbol"] = detail["symbol"].astype(str)
    detail["list_date"] = _as_iso(detail["list_date"], "details list_date", allow_null=True)
    detail["delist_date"] = _as_iso(detail["delist_date"], "details delist_date", allow_null=True)
    detail = detail.sort_values("symbol", kind="mergesort").reset_index(drop=True)

    # Sorted trading-day calendar; ISO strings sort lexically == chronologically.
    listed_days = np.sort(_as_iso(trading_days["date"], "trading_days date").to_numpy())
    list_date_arr = detail["list_date"].to_numpy(dtype=object)
    delist_date_arr = detail["delist_date"].to_numpy(dtype=object)
    has_list_date = pd.notna(detail["list_date"]).to_numpy()
    has_delist_date = pd.notna(detail["delist_date"]).to_numpy()
    # First calendar position >= list_date (side="left"); NaT list dates handled below.
    pos_list = np.searchsorted(
        listed_days, np.where(has_list_date, list_date_arr, ""), side="left"
    )
    # ISO strings compare lexically == chronologically, so active_as_of reduces to
    # scalar string comparisons per date on the raw arrays (avoids the slow
    # object-dtype Series comparison path recomputed per date).
    list_le = np.where(has_list_date, list_date_arr, "")  # empty string sorts <= any date
    detail_names = detail["name"].to_numpy(dtype=object)
    # risk_warning depends only on the name; cache per unique name (names repeat
    # heavily across the ~5000-symbol universe, and the daily override rarely
    # changes them), so we never re-run the regex on 1M repeated strings.
    _rw_cache: dict[object, bool] = {}

    def _risk_warning_cached(name: object) -> bool:
        cached = _rw_cache.get(name)
        if cached is None:
            cached = _risk_warning(name)
            _rw_cache[name] = cached
        return cached

    # Per-date daily status/name, deduplicated to one row per symbol.  Group the
    # whole daily frame by date ONCE (a single pass over all rows) instead of
    # rescanning every row with an object-array ``== date`` comparison per date —
    # the latter is O(all_rows) per date and dominates at universe scale.
    daily_norm = daily.copy()
    daily_norm["symbol"] = daily_norm["symbol"].astype(str)
    daily_norm["_date"] = _as_iso(daily_norm["date"], "daily date")
    daily_by_date: dict[str, pd.DataFrame] = {
        str(day): grp.drop_duplicates("symbol", keep="last").set_index("symbol")
        for day, grp in daily_norm.groupby("_date", sort=False)
    }
    _empty_daily = daily_norm.iloc[0:0].set_index("symbol")

    if not analysis_dates:
        return pd.DataFrame(columns=MEMBERSHIP_COLUMNS)

    per_date_frames: list[pd.DataFrame] = []
    for analysis_date in analysis_dates:
        block = detail.copy()
        block["date"] = analysis_date

        # active_as_of: listed on/before date and not delisted on/before date.
        listed_ok = list_le <= analysis_date
        not_delisted = ~has_delist_date | (
            np.where(has_delist_date, delist_date_arr, "") > analysis_date
        )
        block["active_as_of"] = listed_ok & not_delisted

        # listing_trading_days via searchsorted: trading days in [list_date, date].
        pos_analysis = np.searchsorted(listed_days, analysis_date, side="right")
        listing_days = np.where(has_list_date, pos_analysis - pos_list, 0)
        block["listing_trading_days"] = listing_days

        # in_trade_list membership for this date.
        trade_list = trade_lists.get(analysis_date, pd.DataFrame(columns=["date", "symbol"]))
        if not isinstance(trade_list, pd.DataFrame) or not {"date", "symbol"}.issubset(trade_list.columns):
            raise DataContractError("trade_list missing required columns: ['date', 'symbol']")
        if trade_list.empty:
            trade_symbols: set[str] = set()
        else:
            tl_dates = _validated_date_column(trade_list, "trade_list")
            trade_symbols = set(
                trade_list.loc[tl_dates.eq(analysis_date), "symbol"].astype(str)
            )
        block["in_trade_list"] = detail["symbol"].isin(trade_symbols).to_numpy()

        # trade_status / name from this date's daily snapshot.
        day_slice = daily_by_date.get(analysis_date, _empty_daily)
        status_map = day_slice["trade_status"].reindex(detail["symbol"])
        block["trade_status"] = status_map.fillna(0).to_numpy()
        name_from_daily = day_slice["name"].reindex(detail["symbol"]).to_numpy(dtype=object)
        name_arr = np.where(pd.notna(name_from_daily), name_from_daily, detail_names)
        block["name"] = name_arr
        block["risk_warning"] = np.fromiter(
            (_risk_warning_cached(n) for n in name_arr), dtype=bool, count=len(name_arr)
        )

        # Exclusion priority (np.select preserves the original if-cascade order):
        # first True wins.
        reason = np.select(
            [
                ~block["in_trade_list"].to_numpy(),
                ~block["active_as_of"].to_numpy(),
                block["risk_warning"].to_numpy(),
                block["trade_status"].to_numpy() != 1,
                block["listing_trading_days"].to_numpy() < min_listing_days,
            ],
            [
                "not_trade_listed",
                "not_active_as_of",
                "risk_warning",
                "suspended",
                "listing_age",
            ],
            default="",
        )
        block["exclusion_reason"] = reason
        block["universe"] = "all_a"
        block["included"] = block["exclusion_reason"].eq("")
        block["source"] = "panda_data"
        block["snapshot_date"] = analysis_date
        per_date_frames.append(block[MEMBERSHIP_COLUMNS])

    return pd.concat(per_date_frames, ignore_index=True)



def _snapshot_date(weights: pd.DataFrame, requested_date: str) -> str:
    candidates = weights.loc[weights["date"].le(requested_date), "date"]
    if candidates.empty:
        raise DataContractError(f"missing_historical_snapshot:{requested_date}")
    return str(candidates.max())


def expand_index_membership(weights: pd.DataFrame, requested_dates: list[str]) -> pd.DataFrame:
    """Expand historical index weight snapshots without future backfilling."""
    if not isinstance(weights, pd.DataFrame) or not {"date", "symbol"}.issubset(weights.columns):
        raise DataContractError("index weights missing required columns: ['date', 'symbol']")
    normalized = weights.copy()
    normalized["date"] = _as_iso(normalized["date"], "weights date")
    normalized_requested_dates = _as_iso(pd.Series(requested_dates), "requested date")
    rows = []
    for analysis_date in normalized_requested_dates:
        snapshot = _snapshot_date(normalized, analysis_date)
        members = normalized.loc[normalized["date"].eq(snapshot)].copy()
        members["date"] = analysis_date
        members["snapshot_date"] = snapshot
        rows.append(members)
    if not rows:
        return normalized.assign(snapshot_date=pd.Series(dtype=str)).iloc[0:0]
    expanded = pd.concat(rows, ignore_index=True)
    if expanded.duplicated(["date", "symbol"]).any():
        raise DataContractError("duplicate index membership primary keys: date,symbol")
    return (
        expanded
        .sort_values(["date", "symbol", "snapshot_date"], kind="mergesort")
        .reset_index(drop=True)
    )


def expand_index_memberships(
    weights_by_universe: Mapping[str, pd.DataFrame], requested_dates: list[str]
) -> pd.DataFrame:
    """Expand multiple point-in-time index universes with explicit identities.

    Each mapping value is an index-weight snapshot table.  For every requested
    date, only the latest snapshot on or before that date is used; a later
    snapshot is never used as a proxy for an earlier analysis date.
    """
    if not isinstance(weights_by_universe, Mapping):
        raise DataContractError("index weights must be a mapping of universe to DataFrame")
    if set(weights_by_universe) != INDEX_UNIVERSES:
        expected = "hs300/zz500/chinext/star50"
        raise DataContractError(f"index weights must contain exactly {expected}")

    rows = []
    for universe, weights in weights_by_universe.items():
        expanded = expand_index_membership(weights, requested_dates).copy()
        expanded["universe"] = universe
        expanded["included"] = True
        expanded["exclusion_reason"] = ""
        expanded["source"] = expanded.get("source", "panda_data")
        expanded["audit_quality"] = "historical_snapshot"
        rows.append(expanded)

    if not rows:
        return pd.DataFrame(
            columns=[
                "date", "universe", "symbol", "snapshot_date", "audit_quality",
            ]
        )

    out = pd.concat(rows, ignore_index=True)
    if out.duplicated(["date", "universe", "symbol"]).any():
        raise DataContractError(
            "duplicate index membership primary keys: date,universe,symbol"
        )
    return out.sort_values(["date", "universe", "symbol"]).reset_index(drop=True)


__all__ = [
    "build_all_a_membership",
    "build_all_a_membership_range",
    "expand_index_membership",
    "expand_index_memberships",
    "_active_as_of",
    "_exclusion_reason",
    "_snapshot_date",
]
