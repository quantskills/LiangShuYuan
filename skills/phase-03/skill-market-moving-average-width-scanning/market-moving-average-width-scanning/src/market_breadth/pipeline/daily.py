"""Daily orchestration using the same calculation path as backfill."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from collections.abc import Sequence

import pandas as pd

from market_breadth.data_adapter.gateway import MarketDataGateway
from market_breadth.models import Settings
from market_breadth.pipeline.backfill import (
    cached_result_for_date,
    fetch_and_normalize,
    load_persisted_result,
    merge_results,
    persist_result,
    slice_result_dates,
    trading_date_offset,
    trading_dates_between,
)
from market_breadth.pipeline.common import calculate_range, filter_result_universes


def run_daily(
    gateway: MarketDataGateway,
    settings: Settings,
    date: str,
    output_root: Path | None = None,
    *,
    recompute_start_date: str | None = None,
    revision_reason: str | None = None,
    universes: Sequence[str] | None = None,
):
    def selected(result):
        return filter_result_universes(result, universes) if universes is not None else result

    if recompute_start_date is not None and not revision_reason:
        raise ValueError("revision_reason is required with recompute_start_date")
    if recompute_start_date is None:
        if output_root is not None:
            persisted = load_persisted_result(output_root, settings, universes=universes)
            if persisted is not None:
                cached, _ = persisted
                cached_dates = set(pd.to_datetime(cached.breadth["date"], errors="coerce").dt.strftime("%Y-%m-%d"))
                if date in cached_dates:
                    return slice_result_dates(selected(cached), {date})
        cached = cached_result_for_date(gateway, settings, date, universes)
        if cached is not None:
            return slice_result_dates(selected(cached), {date})
    warmup_rows = max(settings.ma_windows) + settings.percentile_window + max(settings.change_windows)
    calendar = gateway.trade_calendar(
        (pd.Timestamp(date) - pd.DateOffset(years=4)).strftime("%Y-%m-%d"), date
    )
    requested = trading_dates_between(calendar, date, date)
    if not requested:
        raise ValueError(f"{date} is not a completed trading day")
    revision_start = recompute_start_date or date
    start = trading_date_offset(calendar, revision_start, -warmup_rows)
    inputs = fetch_and_normalize(gateway, start, date, settings)
    calculated = calculate_range(inputs, settings)
    if revision_reason:
        calculated = replace(
            calculated,
            revision_reason=revision_reason,
            quality=calculated.quality.assign(revision_reason=revision_reason),
        )
    if output_root is not None:
        persisted = load_persisted_result(output_root, settings, universes=universes)
        scoped_calculated = selected(calculated)
        if persisted is not None:
            result = merge_results(persisted[0], scoped_calculated)
        else:
            result = scoped_calculated
        persist_result(output_root, result, start, date, settings, universes=universes)
        return slice_result_dates(selected(result), {date})
    return slice_result_dates(selected(calculated), {date})


__all__ = ["run_daily"]
