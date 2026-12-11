from __future__ import annotations

import hashlib

import pandas as pd

from market_breadth.models import Settings
from market_breadth.pipeline.backfill import run_backfill

from test_pipeline_consistency import FakeGateway


def _settings() -> Settings:
    return Settings(
        rule_version="rules-v1", data_version="data-v1", price_mode="qfq",
        ma_windows=(5, 20, 60, 120), percentile_window=20, change_windows=(5, 20),
        min_listing_days=1, coverage_block_below=0.9, coverage_warn_below=0.95,
        low_percentile=0.1, high_percentile=0.9, confirm_days=2,
        arrangement_tolerance=0.01, peak_lookback=20, peak_min_drop=0.05,
        benchmark_names={
            "all_a": "全指", "hs300": "沪深300", "zz500": "中证500",
            "chinext": "创业板指", "star50": "科创50",
        },
    )


def _stable_hash(result) -> str:
    payload = result.breadth.sort_values(list(result.breadth.columns), kind="mergesort")
    return hashlib.sha256(payload.to_json(orient="split").encode()).hexdigest()


def _append_future_fixture(gateway: FakeGateway, date: str) -> None:
    gateway._calendar = pd.concat([
        gateway._calendar, pd.DataFrame({"date": [date], "is_trading_day": [1]}),
    ], ignore_index=True)
    day = len(gateway._calendar) - 1
    gateway._prices = pd.concat([
        gateway._prices,
        pd.DataFrame([
            {"date": date, "symbol": symbol, "close": 100 + index + day * 0.01,
             "trade_status": 1, "name": "正常"}
            for index, symbol in enumerate(gateway.symbols)
        ]),
    ], ignore_index=True)
    gateway._index_prices = pd.concat([
        gateway._index_prices,
        pd.DataFrame([
            {"date": date, "symbol": benchmark, "close": 3000 + day + index}
            for index, benchmark in enumerate(gateway.benchmark_symbols.values())
        ]),
    ], ignore_index=True)


def test_appending_future_rows_does_not_change_past() -> None:
    gateway = FakeGateway()
    settings = _settings()
    before = run_backfill(gateway, settings, "2026-03-30", "2026-03-30")
    _append_future_fixture(gateway, "2026-04-01")
    after = run_backfill(gateway, settings, "2026-03-30", "2026-03-30")
    assert _stable_hash(before) == _stable_hash(after)
