from __future__ import annotations

import pandas as pd
import pytest

from market_breadth.models import Settings
from market_breadth.pipeline.backfill import run_backfill
from market_breadth.pipeline.daily import run_daily
from market_breadth.storage.publisher import write_and_validate_stage


@pytest.fixture
def settings() -> Settings:
    return Settings(
        rule_version="rules-v1",
        data_version="data-v1",
        price_mode="qfq",
        ma_windows=(5, 20, 60, 120),
        percentile_window=20,
        change_windows=(5, 20),
        min_listing_days=1,
        coverage_block_below=0.9,
        coverage_warn_below=0.95,
        low_percentile=0.1,
        high_percentile=0.9,
        confirm_days=2,
        arrangement_tolerance=0.01,
        peak_lookback=20,
        peak_min_drop=0.05,
        benchmark_names={
            "all_a": "全指", "hs300": "沪深300", "zz500": "中证500",
            "chinext": "创业板指", "star50": "科创50",
        },
    )


class FakeGateway:
    universes = ("all_a", "hs300", "zz500", "chinext", "star50")
    symbols = tuple(f"00000{i}.SZ" for i in range(1, 6))
    benchmark_symbols = {
        "all_a": "000985.CSI", "hs300": "000300.SH", "zz500": "000905.SH",
        "chinext": "399006.SZ", "star50": "000688.SH",
    }

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self._calendar = pd.DataFrame({
            "date": pd.date_range("2024-01-01", "2026-03-31", freq="B").strftime("%Y-%m-%d"),
            "is_trading_day": 1,
        })
        dates = self._calendar["date"].tolist()
        self._prices = pd.DataFrame([
            {"date": date, "symbol": symbol, "close": 100 + index + day * 0.01,
             "trade_status": 1, "name": "正常"}
            for day, date in enumerate(dates)
            for index, symbol in enumerate(self.symbols)
        ])
        self._index_prices = pd.DataFrame([
            {"date": date, "symbol": benchmark, "close": 3000 + day + index}
            for day, date in enumerate(dates)
            for index, benchmark in enumerate(self.benchmark_symbols.values())
        ])

    def trading_dates(self, start: str, end: str) -> list[str]:
        return self._calendar.loc[
            self._calendar["date"].between(start, end), "date"
        ].tolist()

    def trade_calendar(self, start_date: str, end_date: str) -> pd.DataFrame:
        self.calls.append(("trade_calendar", start_date, end_date))
        return self._calendar.loc[self._calendar["date"].between(start_date, end_date)].copy()

    def trade_list(self, date: str) -> pd.DataFrame:
        return pd.DataFrame({"date": self.symbols, "symbol": self.symbols}).assign(date=date)

    def stock_daily(self, symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
        self.calls.append(("stock_daily", start_date, end_date))
        return self._prices.loc[
            self._prices["symbol"].isin(symbols)
            & self._prices["date"].between(start_date, end_date)
        ].copy()

    def stock_detail(self, symbols: list[str]) -> pd.DataFrame:
        return pd.DataFrame({
            "symbol": symbols, "name": "正常", "list_date": "2020-01-01",
            "delist_date": None, "status": 1,
        })

    def index_detail(self) -> pd.DataFrame:
        return pd.DataFrame({
            "symbol": list(self.benchmark_symbols.values()),
            "name": ["全指", "沪深300", "中证500", "创业板指", "科创50"],
            "status": 1,
        })

    def index_weights(self, index_symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
        symbol = self.symbols[list(self.benchmark_symbols.values()).index(index_symbol)]
        return pd.DataFrame({"date": [start_date], "symbol": [symbol], "weight": [1.0]})

    def index_daily(self, symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
        return self._index_prices.loc[
            self._index_prices["symbol"].isin(symbols)
            & self._index_prices["date"].between(start_date, end_date)
        ].copy()


@pytest.fixture
def fake_gateway() -> FakeGateway:
    return FakeGateway()


def canonicalize(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.sort_values(list(frame.columns), kind="mergesort").reset_index(drop=True)


def test_backfill_equals_repeated_daily_runs(fake_gateway, settings, tmp_path) -> None:
    batch = run_backfill(fake_gateway, settings, "2026-01-02", "2026-03-31", tmp_path / "batch")
    daily = pd.concat([
        run_daily(fake_gateway, settings, date, tmp_path / "daily").breadth
        for date in fake_gateway.trading_dates("2026-01-02", "2026-03-31")
    ], ignore_index=True)
    pd.testing.assert_frame_equal(
        canonicalize(batch.breadth), canonicalize(daily), check_dtype=True
    )


def test_calculated_result_can_be_staged_with_configured_index_labels(fake_gateway, settings, tmp_path) -> None:
    result = run_backfill(fake_gateway, settings, "2026-01-02", "2026-03-31")
    payload = result.daily_payloads["2026-03-31"]

    assert {
        record["benchmark_index"] for record in payload["index_comparison"]
    } == set(fake_gateway.benchmark_symbols.values())
    write_and_validate_stage(result, tmp_path / "stage")
    assert "五个指数比较" in (tmp_path / "stage/latest/report.md").read_text(encoding="utf-8")


def test_daily_reuses_persisted_history_across_gateway_instances(fake_gateway, settings, tmp_path) -> None:
    output_root = tmp_path / "history"
    run_daily(fake_gateway, settings, "2026-03-31", output_root)
    replacement = FakeGateway()
    got = run_daily(replacement, settings, "2026-03-31", output_root)
    assert not replacement.calls
    assert got.breadth["date"].astype(str).eq("2026-03-31").all()


def test_daily_cache_reuse_filters_requested_universes(fake_gateway, settings, tmp_path) -> None:
    output_root = tmp_path / "history"
    run_daily(fake_gateway, settings, "2026-03-31", output_root)
    replacement = FakeGateway()
    got = run_daily(replacement, settings, "2026-03-31", output_root, universes=("hs300",))
    assert set(got.breadth["universe"]) == {"hs300"}
    assert replacement.calls


def test_daily_fetches_incremental_tail_with_warmup(fake_gateway, settings, tmp_path) -> None:
    output_root = tmp_path / "history"
    run_daily(fake_gateway, settings, "2026-03-30", output_root)
    fake_gateway.calls.clear()
    run_daily(fake_gateway, settings, "2026-03-31", output_root)
    stock_calls = [call for call in fake_gateway.calls if call[0] == "stock_daily"]
    assert stock_calls == [("stock_daily", "2025-08-19", "2026-03-31")]


def test_revision_fetch_includes_warmup_overlap_and_persists_reason(fake_gateway, settings, tmp_path) -> None:
    output_root = tmp_path / "history"
    result = run_daily(
        fake_gateway, settings, "2026-03-31", output_root,
        recompute_start_date="2026-03-27", revision_reason="late source correction",
    )
    stock_calls = [call for call in fake_gateway.calls if call[0] == "stock_daily"]
    assert stock_calls[-1] == ("stock_daily", "2025-08-15", "2026-03-31")
    assert result.revision_reason == "late source correction"
    assert result.quality["revision_reason"].eq("late source correction").all()

    replacement = FakeGateway()
    loaded = run_daily(replacement, settings, "2026-03-31", output_root)
    assert not replacement.calls
    assert loaded.revision_reason == "late source correction"
