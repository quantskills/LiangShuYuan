"""Batch orchestration around the shared pure calculation pipeline."""

from __future__ import annotations

from datetime import date as date_type
from pathlib import Path
from collections.abc import Sequence

import pandas as pd
from io import StringIO
import json

from market_breadth.data_adapter.benchmarks import resolve_benchmark_symbols
from market_breadth.data_adapter.gateway import MarketDataGateway
from market_breadth.errors import DataContractError, InsufficientCoverageError
from market_breadth.models import Settings
from market_breadth.pipeline.common import (
    NormalizedInputs,
    PipelineResult,
    calculate_range,
)
from market_breadth.storage.cache import validate_cache, write_cache


_RESULT_CACHE: dict[tuple[int, int, tuple[str, ...]], list[PipelineResult]] = {}
ALL_UNIVERSES = ("all_a", "hs300", "zz500", "chinext", "star50")


def _universe_scope(universes: Sequence[str] | None) -> tuple[str, ...]:
    return tuple(sorted(set(universes or ALL_UNIVERSES)))


def _cache_params(universes: Sequence[str] | None) -> dict[str, object]:
    return {"kind": "historical", "universes": list(_universe_scope(universes))}


def trading_dates_between(calendar: pd.DataFrame, start_date: str, end_date: str) -> list[str]:
    dates = pd.to_datetime(calendar["date"], errors="raise").dt.strftime("%Y-%m-%d")
    return sorted(dates.loc[dates.between(start_date, end_date)].unique().tolist())


def trading_date_offset(calendar: pd.DataFrame, requested_date: str, rows: int) -> str:
    dates = sorted(pd.to_datetime(calendar["date"], errors="raise").dt.strftime("%Y-%m-%d").unique())
    if requested_date not in dates:
        raise InsufficientCoverageError(f"calendar does not contain requested date {requested_date}")
    position = dates.index(requested_date) + rows
    if position < 0 or position >= len(dates):
        raise InsufficientCoverageError(
            f"calendar does not cover {rows} trading rows from {requested_date}"
        )
    return dates[position]


def fetch_and_normalize(
    gateway: MarketDataGateway, start_date: str, end_date: str, settings: Settings,
) -> NormalizedInputs:
    calendar = gateway.trade_calendar(start_date, end_date)
    dates = trading_dates_between(calendar, start_date, end_date)
    # ``get_trade_list`` is capped at one date per response by the plan quota
    # (~5k rows ≈ the full daily universe), so the tradable universe must be
    # enumerated per date.  The expensive fan-out lives in ``stock_daily`` /
    # ``index_weights`` instead, both collapsed to far fewer calls.
    trade_lists = {date: gateway.trade_list(date) for date in dates}
    symbols = sorted({str(symbol) for frame in trade_lists.values() for symbol in frame["symbol"]})
    stock_detail = gateway.stock_detail(symbols)
    index_detail = gateway.index_detail()
    benchmark_symbols = resolve_benchmark_symbols(
        index_detail, settings.benchmark_names, settings.benchmark_symbols
    )
    index_weights = {
        universe: gateway.index_weights(symbol, start_date, end_date)
        for universe, symbol in benchmark_symbols.items()
        if universe != "all_a"
    }
    index_daily = gateway.index_daily(list(benchmark_symbols.values()), start_date, end_date)
    stock_daily = gateway.stock_daily(symbols, start_date, end_date)
    return NormalizedInputs(
        calendar=calendar,
        trade_lists=trade_lists,
        stock_daily=stock_daily,
        stock_detail=stock_detail,
        index_detail=index_detail,
        index_weights=index_weights,
        index_daily=index_daily,
    )


def slice_result_dates(result: PipelineResult, dates: set[str]) -> PipelineResult:
    def sliced(frame: pd.DataFrame) -> pd.DataFrame:
        if "date" not in frame:
            return frame.copy()
        values = pd.to_datetime(frame["date"], errors="coerce").dt.strftime("%Y-%m-%d")
        return frame.loc[values.isin(dates)].reset_index(drop=True)

    sliced_breadth = sliced(result.breadth)
    # ``start_date``/``end_date`` describe the actual coverage of the result's
    # breadth frame (matching ``calculate_range``), so recompute them from the
    # sliced dates.  Passing through the pre-slice values would let a narrow
    # publish window inherit the full cached range and make MANIFEST misreport
    # its coverage.
    breadth_dates = pd.to_datetime(sliced_breadth["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    return PipelineResult(
        sliced(result.universe_membership), sliced_breadth,
        sliced(result.derived_indicators), sliced(result.market_states),
        sliced(result.index_comparison), sliced(result.pairwise_spreads),
        {date: result.daily_payloads[date] for date in sorted(dates) if date in result.daily_payloads},
        sliced(result.quality),
        result.revision_reason, result.source_revision,
        breadth_dates.min() if not breadth_dates.empty else None,
        breadth_dates.max() if not breadth_dates.empty else None,
    )


def _frame_payload(frame: pd.DataFrame) -> str:
    return frame.to_json(orient="split", date_format="iso", date_unit="ns")


def _frame_from_payload(payload: str) -> pd.DataFrame:
    return pd.read_json(StringIO(payload), orient="split")


def result_to_cache_payload(result: PipelineResult) -> dict[str, object]:
    return {
        "universe_membership": _frame_payload(result.universe_membership),
        "breadth": _frame_payload(result.breadth),
        "derived_indicators": _frame_payload(result.derived_indicators),
        "market_states": _frame_payload(result.market_states),
        "index_comparison": _frame_payload(result.index_comparison),
        "pairwise_spreads": _frame_payload(result.pairwise_spreads),
        "quality": _frame_payload(result.quality),
        "daily_payloads": result.daily_payloads,
        "revision_reason": result.revision_reason,
        "source_revision": result.source_revision,
        "start_date": result.start_date,
        "end_date": result.end_date,
    }


def result_from_cache_payload(payload: dict[str, object]) -> PipelineResult:
    return PipelineResult(
        _frame_from_payload(str(payload["universe_membership"])),
        _frame_from_payload(str(payload["breadth"])),
        _frame_from_payload(str(payload["derived_indicators"])),
        _frame_from_payload(str(payload["market_states"])),
        _frame_from_payload(str(payload["index_comparison"])),
        _frame_from_payload(str(payload["pairwise_spreads"])),
        dict(payload["daily_payloads"]),
        _frame_from_payload(str(payload["quality"])),
        payload.get("revision_reason"),
        str(payload.get("source_revision", "source-v1")),
        payload.get("start_date"), payload.get("end_date"),
    )


def _cache_contract(settings: Settings) -> dict[str, str]:
    return {
        "rule_revision": settings.rule_version,
        "data_revision": settings.data_version,
        "source_revision": settings.source_revision,
    }


def load_persisted_result(root: Path, settings: Settings, *, universes: Sequence[str] | None = None) -> tuple[PipelineResult, dict[str, object]] | None:
    entries = root / "entries"
    if not entries.exists():
        return None
    contract = _cache_contract(settings)
    candidates: list[tuple[str, int, dict[str, object]]] = []
    for path in entries.glob("*.json"):
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        try:
            valid = validate_cache(
                envelope, "pipeline_result", _cache_params(universes), settings.data_version,
                rule_revision=contract["rule_revision"], data_revision=contract["data_revision"],
                source_revision=contract["source_revision"], require_date_range=True,
                infer_date_range=True,
            )
        except DataContractError:
            continue
        if not valid or not isinstance(envelope.get("payload"), dict):
            continue
        date_end = envelope["date_end"]
        try:
            modified = path.stat().st_mtime_ns
        except OSError:
            continue
        candidates.append((str(date_end), modified, envelope))
    if not candidates:
        return None
    _, _, envelope = max(candidates, key=lambda item: (item[0], item[1]))
    try:
        result = result_from_cache_payload(envelope["payload"])
    except (KeyError, TypeError, ValueError, pd.errors.ParserError):
        return None
    return result, envelope


def persist_result(
    root: Path, result: PipelineResult, date_start: str, date_end: str, settings: Settings,
    *, universes: Sequence[str] | None = None,
) -> Path:
    contract = _cache_contract(settings)
    return write_cache(
        root, "pipeline_result", _cache_params(universes), settings.data_version,
        result_to_cache_payload(result), date_start=date_start, date_end=date_end,
        **contract, metadata={"revision_reason": result.revision_reason},
    )


def merge_results(history: PipelineResult, update: PipelineResult) -> PipelineResult:
    def merged(left: pd.DataFrame, right: pd.DataFrame) -> pd.DataFrame:
        if "date" not in left.columns or "date" not in right.columns:
            return right.copy()
        combined = pd.concat([left, right], ignore_index=True)
        date_columns = [column for column in ("date", "universe", "symbol", "ma_window", "left_index", "right_index") if column in combined]
        return combined.drop_duplicates(date_columns, keep="last").sort_values(date_columns, kind="mergesort").reset_index(drop=True)

    payloads = {**history.daily_payloads, **update.daily_payloads}
    return PipelineResult(
        merged(history.universe_membership, update.universe_membership),
        merged(history.breadth, update.breadth),
        merged(history.derived_indicators, update.derived_indicators),
        merged(history.market_states, update.market_states),
        merged(history.index_comparison, update.index_comparison),
        merged(history.pairwise_spreads, update.pairwise_spreads),
        payloads,
        merged(history.quality, update.quality),
        update.revision_reason or history.revision_reason,
        update.source_revision,
        history.start_date if history.start_date and update.start_date else update.start_date or history.start_date,
        update.end_date or history.end_date,
    )


def run_backfill(
    gateway: MarketDataGateway,
    settings: Settings,
    start_date: str | None = None,
    end_date: str | None = None,
    output_root: Path | None = None,
    *,
    universes: Sequence[str] | None = None,
) -> PipelineResult:
    if start_date is None or end_date is None:
        end_date = end_date or date_type.today().isoformat()
        start_date = start_date or (pd.Timestamp(end_date) - pd.DateOffset(years=3)).strftime("%Y-%m-%d")
    if pd.Timestamp(start_date) > pd.Timestamp(end_date):
        raise ValueError("start date must not be after end date")

    # Check for a cached result that already covers the full requested range.
    if output_root is not None:
        cached = load_persisted_result(output_root, settings, universes=universes)
        if cached is not None:
            full_result, envelope = cached
            cached_end = str(envelope.get("date_end", ""))
            cached_start = str(envelope.get("date_start", ""))
            if cached_end >= end_date and cached_start <= start_date:
                import logging
                logging.getLogger(__name__).info(
                    "backfill: cache hit (covers %s–%s), skipping data fetch", cached_start, cached_end
                )
                # Determine requested_dates from calendar without a full remote fetch.
                cal_start = (pd.Timestamp(start_date) - pd.DateOffset(years=4)).strftime("%Y-%m-%d")
                calendar = gateway.trade_calendar(cal_start, end_date)
                requested_dates = trading_dates_between(calendar, start_date, end_date)
                return slice_result_dates(full_result, set(requested_dates))

    warmup_rows = max(settings.ma_windows) + settings.percentile_window + max(settings.change_windows)
    calendar = gateway.trade_calendar(
        (pd.Timestamp(start_date) - pd.DateOffset(years=4)).strftime("%Y-%m-%d"), end_date
    )
    requested_dates = trading_dates_between(calendar, start_date, end_date)
    if not requested_dates:
        raise ValueError("requested range contains no trading dates")
    fetch_start = trading_date_offset(calendar, requested_dates[0], -warmup_rows)
    inputs = fetch_and_normalize(gateway, fetch_start, requested_dates[-1], settings)
    full_result = calculate_range(inputs, settings, universes=universes)
    _RESULT_CACHE.setdefault((id(gateway), id(settings), _universe_scope(universes)), []).append(full_result)
    if output_root is not None:
        persist_result(output_root, full_result, fetch_start, requested_dates[-1], settings, universes=universes)
    return slice_result_dates(full_result, set(requested_dates))


def cached_result_for_date(
    gateway: MarketDataGateway, settings: Settings, date: str,
    universes: Sequence[str] | None = None,
) -> PipelineResult | None:
    for result in reversed(_RESULT_CACHE.get((id(gateway), id(settings), _universe_scope(universes)), [])):
        if date in set(pd.to_datetime(result.breadth["date"]).dt.strftime("%Y-%m-%d")):
            return result
    return None


__all__ = ["cached_result_for_date", "fetch_and_normalize", "load_persisted_result", "merge_results", "persist_result", "result_from_cache_payload", "result_to_cache_payload", "run_backfill", "slice_result_dates", "trading_date_offset", "trading_dates_between"]
