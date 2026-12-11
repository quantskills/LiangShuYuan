"""Point-in-time stock and Shenwan L2 eligibility reconstruction."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from .errors import DataContractError


def _date(value: object) -> pd.Timestamp:
    if isinstance(value, str) and value.strip().startswith("0000"):
        raise DataContractError(f"invalid date: {value}")
    parsed = pd.to_datetime(value, format="%Y%m%d", errors="coerce")
    if pd.isna(parsed):
        parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        raise DataContractError(f"invalid date: {value}")
    return pd.Timestamp(parsed).normalize()


def _optional_date(value: object) -> pd.Timestamp | None:
    """Return None for null, zero-date, or unparseable values; raise only for listed_date."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, str) and (not value.strip() or value.strip().startswith("0000")):
        return None
    try:
        return _date(value)
    except DataContractError:
        return None


def _dates(values: Iterable[object]) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([_date(value) for value in values]).sort_values().unique()


def _symbol_column(frame: pd.DataFrame, *names: str) -> str:
    for name in names:
        if name in frame.columns:
            return name
    raise DataContractError(f"missing symbol column; expected one of {', '.join(names)}")


def active_l2_memberships(members: pd.DataFrame, analysis_date: pd.Timestamp) -> pd.DataFrame:
    """Return memberships active at ``analysis_date`` using a half-open interval."""
    required = {"stock_symbol", "l2_code", "in_date", "out_date"}
    missing = required.difference(members.columns)
    if missing:
        raise DataContractError(f"missing membership columns: {', '.join(sorted(missing))}")

    result = members.copy()
    result["in_date"] = result["in_date"].map(_date)
    result["out_date"] = result["out_date"].map(
        lambda value: pd.NaT if (pd.isna(value) or (isinstance(value, str) and value.strip().startswith("0000"))) else _date(value)
    )
    point = _date(analysis_date)
    active = result["in_date"].le(point) & (
        result["out_date"].isna() | result["out_date"].gt(point)
    )
    result = result.loc[active].copy()
    result = result.drop_duplicates(
        subset=["stock_symbol", "l2_code", "in_date", "out_date"]
    )
    if result["stock_symbol"].duplicated().any():
        raise DataContractError("duplicate active stock/L2 membership")
    return result.sort_values(["stock_symbol", "l2_code"], kind="mergesort").reset_index(drop=True)


def _point_symbols(trade_list: pd.DataFrame, point: pd.Timestamp) -> list[str]:
    if "date" not in trade_list.columns:
        raise DataContractError("missing trade-list date column")
    symbol_column = _symbol_column(trade_list, "symbol", "stock_symbol")
    try:
        dates = trade_list["date"].map(_date)
    except DataContractError as exc:
        raise DataContractError("invalid trade-list date") from exc
    result = trade_list.loc[dates.eq(point)]
    return sorted(result[symbol_column].dropna().astype(str).unique().tolist())


def _risk_warning(symbol_changes: pd.DataFrame, symbol: str, point: pd.Timestamp) -> bool:
    if symbol_changes.empty:
        return False
    symbol_column = _symbol_column(symbol_changes, "symbol", "stock_symbol", "name")
    events = symbol_changes.loc[symbol_changes[symbol_column].astype(str).eq(symbol)].copy()
    if "change_date" not in events.columns:
        return False
    try:
        events["_change_date"] = events["change_date"].map(_date)
    except DataContractError as exc:
        raise DataContractError("invalid status-change date") from exc
    events = events.loc[events["_change_date"].le(point)].copy()
    if events.empty:
        return False
    events["_event_text"] = events.apply(
        lambda event: " ".join(
            str(event.get(column, "")) for column in ("type", "description", "name")
        ),
        axis=1,
    )
    events["_is_removal"] = (
        events["_event_text"]
        .str.upper()
        .map(
            lambda text: int(
                any(
                    token in text
                    for token in ("REMOVE", "DELETE", "CANCEL", "解除", "撤销", "取消")
                )
            )
        )
    )
    # No source timestamp is available, so removals precede additions on a
    # shared date, and the remaining event text provides a stable tie-break.
    events = events.sort_values(["_change_date", "_is_removal", "_event_text"], kind="mergesort")
    active = False
    for _, event in events.iterrows():
        text = event["_event_text"].upper()
        if not any(token in text for token in ("ST", "RISK", "退市整理", "特别处理")):
            continue
        if any(token in text for token in ("REMOVE", "DELETE", "CANCEL", "解除", "撤销", "取消")):
            active = False
        else:
            active = True
    return active


def eligible_symbols(
    analysis_date: pd.Timestamp,
    trade_list: pd.DataFrame,
    details: pd.DataFrame,
    status_changes: pd.DataFrame,
    panel: pd.DataFrame,
    calendar: pd.DataFrame | Iterable[object],
    min_listing_days: int = 60,
) -> tuple[list[str], pd.DataFrame]:
    """Reconstruct the eligible stock universe and deterministic rejection reasons."""
    point = _date(analysis_date)
    universe = _point_symbols(trade_list, point)
    return _eligible_from_universe(
        point, universe, details, status_changes, panel, calendar, min_listing_days
    )


def eligible_symbols_on_date(
    analysis_date: pd.Timestamp,
    symbols: Iterable[str],
    details: pd.DataFrame,
    status_changes: pd.DataFrame,
    panel: pd.DataFrame,
    calendar: pd.DataFrame | Iterable[object],
    min_listing_days: int = 60,
) -> set[str]:
    """Return symbols passing the same point-in-time gates on one historical date."""
    eligible, _ = _eligible_from_universe(
        _date(analysis_date),
        sorted({str(symbol) for symbol in symbols}),
        details,
        status_changes,
        panel,
        calendar,
        min_listing_days,
    )
    return set(eligible)


def _eligible_from_universe(
    point: pd.Timestamp,
    universe: list[str],
    details: pd.DataFrame,
    status_changes: pd.DataFrame,
    panel: pd.DataFrame,
    calendar: pd.DataFrame | Iterable[object],
    min_listing_days: int,
) -> tuple[list[str], pd.DataFrame]:
    """Apply all point-in-time eligibility gates to a supplied candidate universe."""
    if min_listing_days < 1:
        raise ValueError("min_listing_days must be positive")
    if not universe:
        return [], pd.DataFrame(columns=["symbol", "reason_code"])

    # ------------------------------------------------------------------ #
    # Pre-process panel once (previously done inside the loop)            #
    # ------------------------------------------------------------------ #
    panel = panel.copy()
    panel["symbol"] = panel["symbol"].astype(str)
    # Fast path: if dates are already datetime64, use vectorized normalization.
    # Fall back to element-wise _date() only when the column is object/string dtype
    # (which handles YYYYMMDD strings and other edge cases).
    date_col = panel["date"]
    if pd.api.types.is_datetime64_any_dtype(date_col):
        panel["date"] = date_col.dt.normalize()
    else:
        panel["date"] = date_col.map(_date)
    panel = panel.loc[panel["date"].le(point)]

    # ------------------------------------------------------------------ #
    # Pre-process calendar / market_dates                                 #
    # ------------------------------------------------------------------ #
    if isinstance(calendar, pd.DataFrame):
        calendar_values = (
            calendar.loc[calendar["is_trade"].astype(bool), "nature_date"]
            if "is_trade" in calendar.columns
            else calendar["nature_date"]
        )
    else:
        calendar_values = calendar
    market_dates = _dates(calendar_values)
    market_dates = market_dates[market_dates <= point]

    # ------------------------------------------------------------------ #
    # Build details lookup with de-dup handling                           #
    # ------------------------------------------------------------------ #
    detail_symbol = _symbol_column(details, "symbol", "stock_symbol")
    # Drop duplicate symbols (keep first) so merge is 1-to-1
    details_dedup = (
        details.assign(_symbol=details[detail_symbol].astype(str))
        .drop_duplicates(subset="_symbol", keep="first")
        .set_index("_symbol")
    )

    # ------------------------------------------------------------------ #
    # Build universe DataFrame and attach details                         #
    # ------------------------------------------------------------------ #
    udf = pd.DataFrame({"symbol": universe})

    # listed_date / de_listed_date
    def _get_listed(sym: str) -> pd.Timestamp | None:
        if sym not in details_dedup.index:
            return None
        return _date(details_dedup.loc[sym, "listed_date"])

    def _get_delisted(sym: str) -> pd.Timestamp | None:
        if sym not in details_dedup.index:
            return None
        return _optional_date(details_dedup.loc[sym, "de_listed_date"])

    listed_series: pd.Series = udf["symbol"].map(_get_listed)   # Timestamp or None
    delisted_series: pd.Series = udf["symbol"].map(_get_delisted)

    udf["listed_ts"] = listed_series
    udf["delisted_ts"] = delisted_series
    udf = udf.set_index("symbol")

    # Convert to datetime64 columns for reliable comparisons
    udf["listed_dt"] = pd.to_datetime(udf["listed_ts"])
    udf["delisted_dt"] = pd.to_datetime(udf["delisted_ts"])

    # ------------------------------------------------------------------ #
    # Gate 1: MISSING_SECURITY_DETAIL                                     #
    # ------------------------------------------------------------------ #
    missing_detail = udf["listed_dt"].isna()

    # ------------------------------------------------------------------ #
    # Gate 2: NOT_LISTED  (listed > point)                                #
    # ------------------------------------------------------------------ #
    not_listed = ~missing_detail & udf["listed_dt"].gt(point)

    # ------------------------------------------------------------------ #
    # Gate 3: DELISTED  (delisted_ts is not None and <= point)            #
    # ------------------------------------------------------------------ #
    delisted_mask = (
        ~missing_detail
        & ~not_listed
        & udf["delisted_dt"].notna()
        & udf["delisted_dt"].le(point)
    )

    # ------------------------------------------------------------------ #
    # Gate 4: RISK_WARNING                                                #
    # Only call _risk_warning for symbols that appear in status_changes   #
    # ------------------------------------------------------------------ #
    risk_candidates = set()
    if not status_changes.empty:
        sc_sym_col = _symbol_column(status_changes, "symbol", "stock_symbol", "name")
        risk_candidates = set(status_changes[sc_sym_col].astype(str).unique())

    # Symbols that must have _risk_warning checked (survived earlier gates)
    needs_risk_check = set(
        udf.index[~missing_detail & ~not_listed & ~delisted_mask]
    ).intersection(risk_candidates)

    risk_warning_symbols: set[str] = set()
    for sym in needs_risk_check:
        if _risk_warning(status_changes, sym, point):
            risk_warning_symbols.add(sym)
    risk_warning_mask = pd.Series(
        udf.index.isin(risk_warning_symbols), index=udf.index, dtype=bool
    )

    # Remaining candidates (survived gates 1-4)
    remaining = ~missing_detail & ~not_listed & ~delisted_mask & ~risk_warning_mask

    # ------------------------------------------------------------------ #
    # Vectorized listing_days via searchsorted                            #
    # Only compute for symbols that survived early gates                  #
    # ------------------------------------------------------------------ #
    listed_remaining = udf.loc[remaining, "listed_dt"]
    # Convert Timestamp objects -> numpy datetime64[ns] int64 for searchsorted
    listed_ns = listed_remaining.values.astype("int64")

    # market_dates is DatetimeIndex (datetime64[ns]); .values is datetime64[ns] array
    # Convert to int64 for fast searchsorted comparison
    market_dates_np_i64 = market_dates.values.astype("int64")
    point_ns = np.int64(point.value)  # int64 nanoseconds

    # number of market_dates in [listed, point]
    right_idx = int(np.searchsorted(market_dates_np_i64, point_ns, side="right"))
    left_idxs = np.searchsorted(market_dates_np_i64, listed_ns, side="left")
    listing_days_arr = np.clip(right_idx - left_idxs, 0, None)
    listing_days_s = pd.Series(listing_days_arr, index=listed_remaining.index)
    udf["listing_days"] = listing_days_s

    insuff_listing = remaining & udf["listing_days"].lt(min_listing_days)

    # ------------------------------------------------------------------ #
    # Vectorized valid_history counts                                     #
    # Only for symbols that passed listing_days gate                      #
    # ------------------------------------------------------------------ #
    need_price_check = remaining & ~insuff_listing

    # Filter panel to symbols that still need checking
    price_check_syms = set(udf.index[need_price_check])
    panel_pc = panel.loc[panel["symbol"].isin(price_check_syms)].copy()

    if not panel_pc.empty:
        # Only count history rows >= listed_date per symbol
        listed_map = udf.loc[list(price_check_syms), "listed_dt"].to_dict()
        panel_pc["_listed"] = pd.to_datetime(panel_pc["symbol"].map(listed_map))
        panel_pc = panel_pc.loc[panel_pc["date"].ge(panel_pc["_listed"])]

        valid_mask = (
            panel_pc["raw_volume"].gt(0)
            & panel_pc["raw_amount"].gt(0)
            & panel_pc["raw_high"].gt(panel_pc["raw_low"])
            & panel_pc["adjusted_close"].notna()
        )
        valid_counts = panel_pc.loc[valid_mask].groupby("symbol").size()
    else:
        valid_counts = pd.Series(dtype=int)

    udf["valid_count"] = udf.index.map(valid_counts).fillna(0).astype(int)
    insuff_price = need_price_check & udf["valid_count"].lt(min_listing_days)

    # ------------------------------------------------------------------ #
    # panel_today: today's bar per symbol                                 #
    # ------------------------------------------------------------------ #
    panel_today_syms = set(udf.index[need_price_check & ~insuff_price])
    panel_today = (
        panel.loc[
            panel["symbol"].isin(panel_today_syms) & panel["date"].eq(point)
        ]
        .drop_duplicates(subset="symbol", keep="first")
        .set_index("symbol")
    )

    # MISSING_ANALYSIS_BAR: need today's bar but it doesn't exist
    after_price_gate = need_price_check & ~insuff_price
    missing_bar = after_price_gate & ~udf.index.isin(panel_today.index)

    # ------------------------------------------------------------------ #
    # Gates 8-10: SUSPENDED / NON_POSITIVE_LIQUIDITY / ONE_PRICE_BAR     #
    # Work only on symbols with a today bar                               #
    # ------------------------------------------------------------------ #
    has_bar = after_price_gate & ~missing_bar
    bar_syms = udf.index[has_bar]

    today_sub = panel_today.loc[panel_today.index.isin(bar_syms)]

    # SUSPENDED
    raw_status = today_sub.get("raw_trade_status", pd.Series(0, index=today_sub.index))
    if raw_status is None:
        raw_status = pd.Series(0, index=today_sub.index)
    suspended_s = raw_status.map(
        lambda s: (isinstance(s, str) and s.upper() in {"SUSPENDED", "SUSPEND", "停牌"})
        or (not isinstance(s, str) and s != 0)
    )
    udf["_suspended"] = False
    udf.loc[suspended_s.index, "_suspended"] = suspended_s

    # NON_POSITIVE_LIQUIDITY
    vol_s = pd.to_numeric(today_sub.get("raw_volume", pd.Series(0, index=today_sub.index)), errors="coerce").fillna(0)
    amt_s = pd.to_numeric(today_sub.get("raw_amount", pd.Series(0, index=today_sub.index)), errors="coerce").fillna(0)
    nonpos_liq_s = vol_s.le(0) | amt_s.le(0)
    udf["_nonpos_liq"] = False
    udf.loc[nonpos_liq_s.index, "_nonpos_liq"] = nonpos_liq_s

    # ONE_PRICE_BAR
    high_s = pd.to_numeric(today_sub.get("raw_high", pd.Series(0, index=today_sub.index)), errors="coerce").fillna(0)
    low_s = pd.to_numeric(today_sub.get("raw_low", pd.Series(0, index=today_sub.index)), errors="coerce").fillna(0)
    one_price_s = high_s.le(low_s)
    udf["_one_price"] = False
    udf.loc[one_price_s.index, "_one_price"] = one_price_s

    suspended_mask = has_bar & udf["_suspended"]
    nonpos_liq_mask = has_bar & ~udf["_suspended"] & udf["_nonpos_liq"]
    one_price_mask = has_bar & ~udf["_suspended"] & ~udf["_nonpos_liq"] & udf["_one_price"]

    # ------------------------------------------------------------------ #
    # Assign rejection reasons in priority order via np.select            #
    # ------------------------------------------------------------------ #
    conditions = [
        missing_detail.values,
        not_listed.values,
        delisted_mask.values,
        risk_warning_mask.values,
        insuff_listing.values,
        insuff_price.values,
        missing_bar.values,
        suspended_mask.values,
        nonpos_liq_mask.values,
        one_price_mask.values,
    ]
    choices = [
        "MISSING_SECURITY_DETAIL",
        "NOT_LISTED",
        "DELISTED",
        "RISK_WARNING",
        "INSUFFICIENT_LISTING_HISTORY",
        "INSUFFICIENT_PRICE_HISTORY",
        "MISSING_ANALYSIS_BAR",
        "SUSPENDED",
        "NON_POSITIVE_LIQUIDITY",
        "ONE_PRICE_BAR",
    ]
    reason_arr = np.select(conditions, choices, default=None)
    reason_s = pd.Series(reason_arr, index=udf.index, dtype=object)

    eligible = [sym for sym in universe if reason_s.loc[sym] is None]
    rejected_df = (
        reason_s.dropna()
        .rename("reason_code")
        .reset_index()
    )
    rejected_df = rejected_df[["symbol", "reason_code"]]
    # Preserve original iteration order
    rejected_df = rejected_df.set_index("symbol").loc[
        [sym for sym in universe if reason_s.loc[sym] is not None]
    ].reset_index()
    return eligible, rejected_df
