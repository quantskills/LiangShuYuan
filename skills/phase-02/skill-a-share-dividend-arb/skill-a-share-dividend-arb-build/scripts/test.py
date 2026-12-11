"""Deterministic tests plus an opt-in real Pandadata interface smoke test."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from backtest import (  # noqa: E402
    event_statistics,
    primary_annual_t5_summary,
    render_markdown_report,
    run_full_analysis,
)
from core import (  # noqa: E402
    DEFAULT_SELECTION_THRESHOLD,
    CostConfig,
    DividendArbError,
    PandadataClient,
    apply_default_thresholds,
    assess_tradability,
    calculate_event_return,
    construct_event_database,
    dividend_tax_rate,
    information_available_date,
    is_a_share_symbol,
    prepare_cash_dividends,
    resolve_exit,
    stamp_tax_rate,
)
from research import (  # noqa: E402
    ResearchAggregationConfig,
    ResearchAggregationError,
    aggregate_calendar_time_research,
)
from validate import (  # noqa: E402
    validate_benchmark_frame,
    validate_event_frame,
    validate_frozen_rules,
    validate_manifest,
    validate_metrics,
    validate_research_artifacts,
    write_parquet_verified,
)


RESEARCH_CALENDAR = [
    "20250102",
    "20250103",
    "20250106",
    "20250107",
    "20250108",
    "20250109",
    "20250110",
]


def _production_query_path() -> Path:
    return (
        SCRIPT_DIR.parent.parent
        / "skill-a-share-dividend-arb-production"
        / "scripts"
        / "query.py"
    )


def _production_query_module() -> object:
    path = _production_query_path()
    name = "dividend_arb_production_query_test"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import production query from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _calendar(start: str = "20240101", end: str = "20240630") -> pd.DataFrame:
    dates = pd.date_range(start, end, freq="D")
    return pd.DataFrame(
        {
            "nature_date": dates.strftime("%Y%m%d"),
            "is_trade": (dates.weekday < 5).astype(int),
            "exchange": "SH",
        }
    )


def _daily(
    symbol: str = "000001.SZ",
    start: str = "20240102",
    end: str = "20240628",
) -> pd.DataFrame:
    dates = pd.date_range(start, end, freq="B")
    base = 10 + np.linspace(0, 0.5, len(dates))
    return pd.DataFrame(
        {
            "symbol": symbol,
            "date": dates.strftime("%Y%m%d"),
            "name": "平安银行",
            "open": base,
            "close": base + 0.02,
            "high": base + 0.10,
            "low": base - 0.10,
            "pre_close": base - 0.01,
            "limit_up": base * 1.10,
            "limit_down": base * 0.90,
            "trade_status": 0,
            "volume": 1_000_000,
            "amount": 30_000_000,
        }
    )


def _cash(
    *,
    symbol: str = "000001.SZ",
    announcement: str = "20240201",
    record: str = "20240301",
    ex_date: str = "20240304",
    gross: float = 6.5003,
    round_lot: float = 10,
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "symbol": symbol,
                "announcement_date": announcement,
                "record_date": record,
                "ex_date": ex_date,
                "payment_date": ex_date,
                "div_cash_gross": gross,
                "round_lot": round_lot,
                "quarter": "2023q4",
            }
        ]
    )


def _dividend(
    *,
    symbol: str = "000001.SZ",
    announcement: str = "20240201",
    ex_date: str = "20240304",
    div_type: str = "cash only",
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "symbol": symbol,
                "announcement_date": announcement,
                "ex_date": ex_date,
                "div_type": div_type,
            }
        ]
    )


def _built(as_of: str = "20240415") -> pd.DataFrame:
    events = construct_event_database(
        _cash(),
        _dividend(),
        _daily(),
        _calendar(),
        as_of=as_of,
        research_start="20240101",
    )
    return apply_default_thresholds(events, {"pre": 0.0, "post": 0.0})


def _zero_costs(*, dividend_tax: float = 0.0) -> CostConfig:
    return CostConfig(
        commission_buy=0.0,
        commission_sell=0.0,
        slippage_buy=0.0,
        slippage_sell=0.0,
        stamp_tax_override=0.0,
        dividend_tax_override=dividend_tax,
    )


def _research_event(
    event_id: str,
    symbol: str,
    *,
    pre_entry: str = "20250102",
    ex_date: str = "20250103",
    exit_date: str = "20250106",
    entry_open: float | None = 10.0,
    ex_open: float | None = 9.5,
    exit_open: float | None = 9.6,
    cash_per_share: float = 1.0,
    data_as_of: str = "20250110",
) -> dict[str, object]:
    row: dict[str, object] = {
        "event_id": event_id,
        "ts_code": symbol,
        "name": symbol,
        "stock_name": symbol,
        "data_as_of": data_as_of,
        "ex_date": ex_date,
        "gross_cash_per_share": cash_per_share,
        "pre_eligible": True,
        "post_eligible": True,
        "pre_default_rule": True,
        "post_default_rule": True,
        "pre_estimated_gross_yield": 0.0625,
        "pre_estimated_net_yield": 0.05,
        "post_estimated_gross_yield": 0.05,
        "pre_entry_date": pre_entry,
        "pre_entry_open": entry_open,
        "post_entry_date": ex_date,
        "post_entry_open": ex_open,
    }
    for offset in range(21):
        suffix = f"d{offset:02d}"
        row[f"path_date_{suffix}"] = None
        row[f"path_open_{suffix}"] = None
        row[f"path_close_{suffix}"] = None
        row[f"path_tradable_{suffix}"] = None
        row[f"path_reason_{suffix}"] = None
    row.update(
        {
            "path_date_d00": ex_date,
            "path_open_d00": ex_open,
            "path_close_d00": ex_open,
            "path_tradable_d00": True,
            "path_date_d01": exit_date,
            "path_open_d01": exit_open,
            "path_close_d01": exit_open,
            "path_tradable_d01": True,
        }
    )
    return row


def _completed_t5_event(
    event_id: str,
    symbol: str,
    *,
    year: int,
    selected: bool = True,
    exit_open: float = 10.2,
) -> dict[str, object]:
    prefix = str(year)
    event = _research_event(
        event_id,
        symbol,
        pre_entry=f"{prefix}0102",
        ex_date=f"{prefix}0103",
        exit_date=f"{prefix}0106",
        data_as_of="20260727",
    )
    event["pre_default_rule"] = selected
    event["post_default_rule"] = selected
    event["pre_reason"] = None
    event["post_reason"] = None
    event["path_date_d05"] = f"{prefix}0110"
    event["path_open_d05"] = exit_open
    event["path_close_d05"] = exit_open
    event["path_tradable_d05"] = True
    return event


def _research_benchmark(dates: list[str] | None = None) -> pd.DataFrame:
    values = dates or RESEARCH_CALENDAR
    close = np.arange(len(values), dtype=float) + 3500
    return pd.DataFrame(
        {
            "date": values,
            "is_trade": 1,
            "symbol": "000300.SH",
            "open": close,
            "close": close,
            "pre_close": close,
        }
    )


def _analysis_with_artifacts(
    events: pd.DataFrame,
    *,
    holding_days: int = 1,
    calendar: list[str] | None = None,
) -> tuple[dict[str, object], pd.DataFrame, pd.DataFrame]:
    sink: dict[str, list[pd.DataFrame]] = {}
    analysis = run_full_analysis(
        events,
        _research_benchmark(calendar),
        holding_days=holding_days,
        horizons=[holding_days],
        costs=_zero_costs(dividend_tax=0.20),
        research_config=ResearchAggregationConfig(max_event_weight=0.05),
        artifact_sink=sink,
    )
    return (
        analysis,
        pd.concat(sink["daily"], ignore_index=True),
        pd.concat(sink["constituents"], ignore_index=True),
    )


class CashUnitTests(unittest.TestCase):
    def test_exact_cash_unit_regression(self) -> None:
        frame = prepare_cash_dividends(_cash())
        self.assertAlmostEqual(
            frame.loc[0, "gross_cash_per_share"],
            0.65003,
            places=12,
        )

    def test_invalid_round_lot_is_not_tradable(self) -> None:
        events = construct_event_database(
            _cash(round_lot=0),
            _dividend(),
            _daily(),
            _calendar(),
            as_of="20240415",
            research_start="20240101",
        )
        self.assertEqual(events.loc[0, "event_status"], "invalid")
        self.assertIn(
            "invalid_round_lot",
            events.loc[0, "event_rejection_reason"],
        )

    def test_non_cash_event_is_rejected(self) -> None:
        events = construct_event_database(
            _cash(),
            _dividend(div_type="cash and stock"),
            _daily(),
            _calendar(),
            as_of="20240415",
            research_start="20240101",
        )
        self.assertFalse(bool(events.loc[0, "pre_eligible"]))
        self.assertIn(
            "cash_only_match_not_unique",
            events.loc[0, "pre_reason"],
        )

    def test_event_id_formula_and_unique(self) -> None:
        events = _built()
        self.assertEqual(
            events.loc[0, "event_id"],
            "000001.SZ|20240201|20240301|20240304",
        )
        self.assertTrue(events["event_id"].is_unique)

    def test_a_share_symbol_whitelist_excludes_b_shares(self) -> None:
        self.assertTrue(is_a_share_symbol("600519.SH"))
        self.assertTrue(is_a_share_symbol("300750.SZ"))
        self.assertTrue(is_a_share_symbol("920001.BJ"))
        self.assertFalse(is_a_share_symbol("900901.SH"))
        self.assertFalse(is_a_share_symbol("200002.SZ"))

    def test_fixed_two_percent_default_rule_boundary(self) -> None:
        events = pd.DataFrame(
            {
                "pre_eligible": [True, True, True, False],
                "post_eligible": [True, True, True, False],
                "pre_estimated_net_yield": [
                    0.019999,
                    DEFAULT_SELECTION_THRESHOLD,
                    np.nan,
                    0.05,
                ],
                "post_estimated_gross_yield": [
                    0.019999,
                    DEFAULT_SELECTION_THRESHOLD,
                    np.nan,
                    0.05,
                ],
            }
        )
        selected = apply_default_thresholds(
            events,
            {
                "pre": DEFAULT_SELECTION_THRESHOLD,
                "post": DEFAULT_SELECTION_THRESHOLD,
            },
        )
        self.assertEqual(
            selected["pre_default_rule"].tolist(),
            [False, True, False, False],
        )
        self.assertEqual(
            selected["post_default_rule"].tolist(),
            [False, True, False, False],
        )

    def test_fixed_two_percent_manifest_validation(self) -> None:
        events = pd.DataFrame(
            {
                "pre_eligible": [True, True],
                "post_eligible": [True, True],
                "pre_estimated_net_yield": [0.019, 0.020],
                "post_estimated_gross_yield": [0.019, 0.020],
            }
        )
        events = apply_default_thresholds(
            events,
            {"pre": 0.02, "post": 0.02},
        )
        manifest = {
            "default_parameters": {"selection_threshold": 0.02},
            "thresholds": {
                "pre_estimated_net_yield": 0.02,
                "post_estimated_gross_yield": 0.02,
                "fixed_value": 0.02,
            },
        }
        validation = validate_frozen_rules(events, manifest)
        self.assertTrue(validation.passed, validation.errors)
        manifest["thresholds"]["post_estimated_gross_yield"] = 0.023
        validation = validate_frozen_rules(events, manifest)
        self.assertFalse(validation.passed)
        self.assertTrue(
            any("fixed threshold mismatch" in error for error in validation.errors)
        )


class PointInTimeTests(unittest.TestCase):
    def test_announcement_is_available_next_trading_day(self) -> None:
        days = (
            pd.date_range("20240101", "20240115", freq="B")
            .strftime("%Y%m%d")
            .tolist()
        )
        self.assertEqual(
            information_available_date(days, "20240105"),
            "20240108",
        )
        self.assertEqual(
            information_available_date(days, "20240106"),
            "20240108",
        )

    def test_signal_and_entry_alignment(self) -> None:
        events = _built()
        self.assertEqual(events.loc[0, "pre_signal_date"], "20240229")
        self.assertEqual(events.loc[0, "pre_entry_date"], "20240301")
        self.assertEqual(events.loc[0, "post_signal_date"], "20240301")
        self.assertEqual(events.loc[0, "post_entry_date"], "20240304")

    def test_future_prices_are_null(self) -> None:
        events = _built(as_of="20240220")
        self.assertIsNone(events.loc[0, "pre_entry_open"])
        self.assertIsNone(events.loc[0, "post_entry_open"])
        self.assertTrue(pd.isna(events.loc[0, "path_open_d00"]))
        self.assertTrue(pd.isna(events.loc[0, "path_tradable_d00"]))

    def test_validation_detects_future_leak(self) -> None:
        events = _built(as_of="20240220")
        events.loc[0, "path_open_d00"] = 99.0
        result = validate_event_frame(
            events,
            calendar=_calendar(),
            require_oos=False,
            require_training=False,
        )
        self.assertFalse(result.passed)
        self.assertTrue(
            any("future path" in error for error in result.errors)
        )

    def test_missing_historical_signal_never_falls_forward(self) -> None:
        daily = _daily()
        daily.loc[
            daily["date"].gt("20240229"), ["open", "close"]
        ] = 99.0
        daily = daily.loc[daily["date"].ne("20240229")]
        events = construct_event_database(
            _cash(),
            _dividend(),
            daily,
            _calendar(),
            as_of="20240415",
            research_start="20240101",
        )
        self.assertFalse(bool(events.loc[0, "pre_eligible"]))
        self.assertTrue(pd.isna(events.loc[0, "pre_estimated_gross_yield"]))
        self.assertIn("missing_signal_daily", events.loc[0, "pre_reason"])


class EventReturnTests(unittest.TestCase):
    def _event(self) -> dict[str, object]:
        event = _research_event(
            "return-event",
            "000001.SZ",
            pre_entry="20250102",
            ex_date="20250103",
            exit_date="20250106",
            entry_open=10.0,
            ex_open=9.5,
            exit_open=9.6,
            cash_per_share=0.65003,
        )
        return event

    def test_raw_cross_ex_return_adds_cash_once(self) -> None:
        event = self._event()
        event["pre_close"] = 9.35
        result = calculate_event_return(
            event,
            mode="pre",
            holding_days=0,
            costs=CostConfig(),
        )
        assert result is not None
        self.assertAlmostEqual(
            result["gross_return"],
            (9.5 + 0.65003) / 10 - 1,
        )

    def test_three_primary_return_layers_reconcile(self) -> None:
        costs = CostConfig(
            commission_buy=0.0003,
            commission_sell=0.0003,
            slippage_buy=0.0005,
            slippage_sell=0.0005,
            stamp_tax_override=0.0005,
            dividend_tax_override=0.20,
        )
        result = calculate_event_return(
            self._event(),
            mode="pre",
            holding_days=1,
            costs=costs,
        )
        assert result is not None
        self.assertAlmostEqual(
            result["dividend_tax_drag"],
            result["gross_return"]
            - result["tax_adjusted_before_trading_cost_return"],
        )
        self.assertAlmostEqual(
            result["trading_cost_drag"],
            result["tax_adjusted_before_trading_cost_return"]
            - result["net_return"],
        )

    def test_post_mode_receives_no_dividend(self) -> None:
        result = calculate_event_return(
            self._event(),
            mode="post",
            holding_days=1,
            costs=CostConfig(),
        )
        assert result is not None
        self.assertEqual(result["gross_cash_per_share"], 0.0)
        self.assertAlmostEqual(result["gross_return"], 9.6 / 9.5 - 1)

    def test_post_t_plus_one_boundary(self) -> None:
        with self.assertRaises(DividendArbError):
            resolve_exit(self._event(), mode="post", holding_days=0)

    def test_delayed_exit_skips_one_price_limit_down(self) -> None:
        event = self._event()
        event["path_tradable_d01"] = False
        event["path_reason_d01"] = "one_price_limit_down"
        event["path_date_d02"] = "20250107"
        event["path_open_d02"] = 9.7
        event["path_close_d02"] = 9.7
        event["path_tradable_d02"] = True
        result = resolve_exit(event, mode="pre", holding_days=1)
        assert result is not None
        self.assertEqual(result["actual_holding_days"], 2)
        self.assertEqual(result["exit_delay_days"], 1)

    def test_event_statistics_always_has_three_return_types(self) -> None:
        stats = event_statistics(
            pd.DataFrame([self._event()]),
            horizons=[1],
            costs=CostConfig(),
        )
        grouped: dict[tuple[object, ...], set[str]] = {}
        for item in stats:
            key = (
                item["mode"],
                item["holding_days"],
                item["sample"],
            )
            grouped.setdefault(key, set()).add(item["return_type"])
        self.assertTrue(grouped)
        for return_types in grouped.values():
            self.assertEqual(
                return_types,
                {
                    "gross",
                    "tax_adjusted_before_trading_cost",
                    "net",
                },
            )


class AnnualPresentationTests(unittest.TestCase):
    def test_selected_t5_summary_is_yearly_and_recomputes_all_period(self) -> None:
        events = pd.DataFrame(
            [
                _completed_t5_event(
                    "annual-2024",
                    "000001.SZ",
                    year=2024,
                    exit_open=10.1,
                ),
                _completed_t5_event(
                    "annual-2025",
                    "000002.SZ",
                    year=2025,
                    exit_open=10.3,
                ),
                _completed_t5_event(
                    "annual-2025-b",
                    "000004.SZ",
                    year=2025,
                    exit_open=10.4,
                ),
                _completed_t5_event(
                    "annual-unselected",
                    "000003.SZ",
                    year=2025,
                    selected=False,
                    exit_open=99.0,
                ),
            ]
        )
        summary = primary_annual_t5_summary(
            events,
            costs=_zero_costs(dividend_tax=0.20),
        )
        expected_keys = {
            "mode",
            "period",
            "event_count",
            "gross_mean",
            "net_mean",
            "net_median",
            "net_std",
            "net_win_rate",
            "net_q05",
            "net_q25",
            "net_q75",
            "net_q95",
            "net_min",
            "net_max",
        }
        self.assertEqual(
            [(row["mode"], row["period"]) for row in summary],
            [
                ("pre", "2024"),
                ("pre", "2025"),
                ("pre", "all"),
                ("post", "2024"),
                ("post", "2025"),
                ("post", "all"),
            ],
        )
        self.assertTrue(all(set(row) == expected_keys for row in summary))
        pre_years = [
            row for row in summary if row["mode"] == "pre" and row["period"] != "all"
        ]
        pre_all = next(
            row for row in summary if row["mode"] == "pre" and row["period"] == "all"
        )
        self.assertEqual(pre_all["event_count"], 3)
        self.assertAlmostEqual(
            pre_all["net_mean"],
            (
                pre_years[0]["net_mean"] * pre_years[0]["event_count"]
                + pre_years[1]["net_mean"] * pre_years[1]["event_count"]
            )
            / pre_all["event_count"],
        )
        self.assertNotAlmostEqual(
            pre_all["net_mean"],
            np.mean([row["net_mean"] for row in pre_years]),
        )
        self.assertLess(pre_all["net_max"], 5.0)

    def test_report_only_shows_confirmed_annual_presentation(self) -> None:
        analysis = {
            "primary_annual_t5": [
                {
                    "mode": mode,
                    "period": "all",
                    "event_count": 2,
                    "gross_mean": 0.03,
                    "net_mean": 0.02,
                    "net_median": 0.01,
                    "net_std": 0.04,
                    "net_win_rate": 0.5,
                    "net_q05": -0.03,
                    "net_q25": -0.01,
                    "net_q75": 0.03,
                    "net_q95": 0.07,
                    "net_min": -0.04,
                    "net_max": 0.08,
                }
                for mode in ("pre", "post")
            ],
            "calendar_time_research": {"modes": {}},
            "warnings": [
                "event_statistics D20 unresolved exits: internal audit",
                "forward monitoring has started but no matching event has completed",
            ],
        }
        report = render_markdown_report(
            analysis,
            data_as_of="20260727",
            row_count=10,
            thresholds={"pre": 0.02, "post": 0.02},
        )
        self.assertIn("逐事件 T+5 年度统计", report)
        self.assertIn("净收益标准差", report)
        self.assertIn("净收益5%分位", report)
        self.assertIn("最大亏损", report)
        self.assertIn("抢权默认门槛：2.00%", report)
        self.assertIn(
            "该结果是每日按交易机会再平衡计算，类似因子研究，"
            "展示策略的大致情况，仅供参考，非可执行仿真回测。",
            report,
        )
        self.assertNotIn("规则期", report)
        self.assertNotIn("方法修订回溯", report)
        self.assertNotIn("新版前瞻", report)
        self.assertNotIn("置信区间", report)
        self.assertNotIn("unresolved exits", report)


class TaxAndTradabilityTests(unittest.TestCase):
    def test_dividend_tax_tiers(self) -> None:
        costs = CostConfig()
        self.assertEqual(
            dividend_tax_rate("20240131", "20240229", costs),
            0.20,
        )
        self.assertEqual(
            dividend_tax_rate("20240131", "20240301", costs),
            0.10,
        )
        self.assertEqual(
            dividend_tax_rate("20240131", "20250201", costs),
            0.00,
        )

    def test_stamp_tax_effective_date(self) -> None:
        costs = CostConfig()
        self.assertEqual(stamp_tax_rate("20230827", costs), 0.001)
        self.assertEqual(stamp_tax_rate("20230828", costs), 0.0005)

    def test_suspension_no_trade_and_limit_checks(self) -> None:
        normal = {
            "open": 10.0,
            "high": 10.1,
            "low": 9.9,
            "limit_up": 11.0,
            "limit_down": 9.0,
            "trade_status": 0,
            "volume": 100,
            "amount": 1000,
        }
        self.assertEqual(
            assess_tradability(
                {**normal, "trade_status": 1}, side="buy"
            )[1],
            "suspended",
        )
        self.assertEqual(
            assess_tradability({**normal, "volume": 0}, side="buy")[1],
            "no_trade",
        )
        self.assertEqual(
            assess_tradability(
                {
                    **normal,
                    "open": 11.0,
                    "high": 11.0,
                    "low": 11.0,
                },
                side="buy",
            )[1],
            "one_price_limit_up",
        )
        self.assertEqual(
            assess_tradability(
                {
                    **normal,
                    "open": 9.0,
                    "high": 9.0,
                    "low": 9.0,
                },
                side="sell",
            )[1],
            "one_price_limit_down",
        )


class DynamicResearchAggregationTests(unittest.TestCase):
    def _aggregate(
        self,
        events: list[dict[str, object]],
        *,
        mode: str = "pre",
        dividend_tax: float = 0.20,
        calendar: list[str] | None = None,
        holding_days: int = 1,
    ) -> object:
        return aggregate_calendar_time_research(
            pd.DataFrame(events),
            calendar_dates=calendar or RESEARCH_CALENDAR,
            mode=mode,
            holding_days=holding_days,
            costs=_zero_costs(dividend_tax=dividend_tax),
            config=ResearchAggregationConfig(max_event_weight=0.05),
        )

    def test_weight_rule_for_1_5_10_20_50_active_events(self) -> None:
        expected = {
            1: (0.05, 0.05, 0.95),
            5: (0.05, 0.25, 0.75),
            10: (0.05, 0.50, 0.50),
            20: (0.05, 1.00, 0.00),
            50: (0.02, 1.00, 0.00),
        }
        for count, (
            event_weight,
            exposure,
            cash,
        ) in expected.items():
            with self.subTest(active_event_count=count):
                events = [
                    _research_event(
                        f"event-{index:02d}",
                        f"{index:06d}.SZ",
                    )
                    for index in range(count)
                ]
                result = self._aggregate(events)
                row = result.daily.loc[
                    result.daily["date"].eq("20250102")
                ].iloc[0]
                self.assertEqual(row["active_event_count"], count)
                self.assertAlmostEqual(row["event_weight"], event_weight)
                self.assertAlmostEqual(
                    row["invested_fraction"], exposure
                )
                self.assertAlmostEqual(row["cash_fraction"], cash)
                interval = result.constituents.loc[
                    result.constituents["date"].eq("20250102")
                ]
                self.assertEqual(len(interval), count)

    def test_active_window_is_half_open(self) -> None:
        result = self._aggregate(
            [_research_event("half-open", "000001.SZ")]
        )
        counts = result.daily.set_index("date")["active_event_count"]
        self.assertEqual(counts["20250102"], 1)
        self.assertEqual(counts["20250103"], 1)
        self.assertEqual(counts["20250106"], 0)

    def test_pre_cash_enters_only_on_interval_crossing_ex_date(self) -> None:
        result = self._aggregate(
            [_research_event("cash-cross", "000001.SZ")],
            dividend_tax=0.20,
        )
        rows = result.constituents.set_index("date")
        first = rows.loc["20250102"]
        second = rows.loc["20250103"]
        self.assertEqual(first["gross_cash_per_share_applied"], 1.0)
        self.assertEqual(
            first["after_tax_cash_per_share_applied"],
            0.8,
        )
        self.assertEqual(second["gross_cash_per_share_applied"], 0.0)
        self.assertEqual(
            second["after_tax_cash_per_share_applied"],
            0.0,
        )
        self.assertAlmostEqual(
            first["gross_event_return"],
            (9.5 + 1.0) / 10.0 - 1,
        )
        self.assertAlmostEqual(
            second["gross_event_return"],
            (9.6 + 1.0) / (9.5 + 1.0) - 1,
        )

    def test_post_has_no_dividend_cash(self) -> None:
        result = self._aggregate(
            [_research_event("post-no-cash", "000001.SZ")],
            mode="post",
        )
        row = result.constituents.iloc[0]
        self.assertEqual(row["date"], "20250103")
        self.assertEqual(row["gross_cash_per_share_applied"], 0.0)
        self.assertEqual(
            row["after_tax_cash_per_share_applied"],
            0.0,
        )
        self.assertAlmostEqual(
            row["gross_event_return"],
            9.6 / 9.5 - 1,
        )

    def test_same_stock_overlapping_events_are_all_kept(self) -> None:
        events = [
            _research_event("same-stock-a", "000001.SZ"),
            _research_event("same-stock-b", "000001.SZ"),
        ]
        result = self._aggregate(events)
        interval = result.constituents.loc[
            result.constituents["date"].eq("20250102")
        ]
        self.assertEqual(len(interval), 2)
        self.assertEqual(interval["ts_code"].nunique(), 1)
        self.assertEqual(
            set(interval["event_id"]),
            {"same-stock-a", "same-stock-b"},
        )
        self.assertEqual(
            result.diagnostics[
                "duplicate_same_stock_constituent_intervals"
            ],
            2,
        )
        self.assertEqual(
            result.diagnostics["capacity_skipped_event_count"],
            0,
        )

    def test_input_order_does_not_change_aggregation(self) -> None:
        events = [
            _research_event("order-c", "000003.SZ"),
            _research_event("order-a", "000001.SZ"),
            _research_event("order-b", "000002.SZ"),
        ]
        original = self._aggregate(events)
        reversed_result = self._aggregate(list(reversed(events)))
        pd.testing.assert_frame_equal(
            original.daily.reset_index(drop=True),
            reversed_result.daily.reset_index(drop=True),
        )
        pd.testing.assert_frame_equal(
            original.constituents.reset_index(drop=True),
            reversed_result.constituents.reset_index(drop=True),
        )

    def test_missing_exact_entry_open_fails_closed(self) -> None:
        event = _research_event(
            "missing-entry",
            "000001.SZ",
            entry_open=None,
        )
        with self.assertRaises(ResearchAggregationError):
            self._aggregate([event])

    def test_missing_exact_interval_open_fails_closed(self) -> None:
        event = _research_event(
            "missing-ex-open",
            "000001.SZ",
            ex_open=None,
        )
        event["post_eligible"] = False
        event["post_default_rule"] = False
        with self.assertRaises(ResearchAggregationError):
            self._aggregate([event])

    def test_pending_event_without_d20_boundary_fails_closed(self) -> None:
        event = _research_event(
            "pending-no-d20",
            "000001.SZ",
            data_as_of="20250103",
        )
        with self.assertRaises(ResearchAggregationError):
            self._aggregate([event], holding_days=5)

    def test_no_portfolio_trade_or_fee_columns_are_emitted(self) -> None:
        result = self._aggregate(
            [_research_event("schema", "000001.SZ")]
        )
        columns = {
            str(column).lower()
            for column in [
                *result.daily.columns,
                *result.constituents.columns,
            ]
        }
        self.assertTrue(
            {
                "shares",
                "position_value",
                "portfolio_weight",
                "turnover",
                "commission",
                "slippage",
                "stamp_tax",
                "trade_id",
                "slot",
            }.isdisjoint(columns)
        )

    def test_sample_boundary_slices_full_calendar_series(self) -> None:
        event = _research_event(
            "cross-boundary",
            "000001.SZ",
            pre_entry="20241230",
            ex_date="20241231",
            exit_date="20250108",
            entry_open=10.0,
            ex_open=9.5,
            exit_open=9.8,
            data_as_of="20250110",
        )
        path_dates = [
            "20241231",
            "20250102",
            "20250103",
            "20250106",
            "20250107",
            "20250108",
        ]
        for offset, date in enumerate(path_dates):
            suffix = f"d{offset:02d}"
            event[f"path_date_{suffix}"] = date
            event[f"path_open_{suffix}"] = 9.5 + 0.05 * offset
            event[f"path_close_{suffix}"] = 9.5 + 0.05 * offset
            event[f"path_tradable_{suffix}"] = True
        calendar = [
            "20241230",
            "20241231",
            "20250102",
            "20250103",
            "20250106",
            "20250107",
            "20250108",
            "20250109",
            "20250110",
        ]
        analysis, _, _ = _analysis_with_artifacts(
            pd.DataFrame([event]),
            holding_days=5,
            calendar=calendar,
        )
        sample = analysis["calendar_time_research"]["modes"]["pre"][
            "sample_aggregations"
        ]["method_revision_backtest"]["gross_descriptive_metrics"]
        self.assertGreater(sample["active_intervals"], 0)
        self.assertEqual(sample["start_date"], "20250102")


class ResearchValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        events = pd.DataFrame(
            [
                _research_event("validation-a", "000001.SZ"),
                _research_event("validation-b", "000001.SZ"),
            ]
        )
        self.analysis, self.daily, self.constituents = (
            _analysis_with_artifacts(events)
        )

    def test_analysis_schema_v3_and_primary_return_layers(self) -> None:
        validation = validate_metrics(
            self.analysis,
            require_oos=False,
        )
        self.assertTrue(validation.passed, validation.errors)
        self.assertEqual(
            self.analysis["analysis_schema_version"],
            "3.0.0",
        )
        self.assertEqual(
            self.analysis["primary_result"]["type"],
            "independent_event_study",
        )
        self.assertFalse(
            self.analysis["auxiliary_result"][
                "is_simulated_strategy_backtest"
            ]
        )

    def test_artifacts_reconcile_and_same_stock_overlap_is_allowed(
        self,
    ) -> None:
        validation = validate_research_artifacts(
            self.daily,
            self.constituents,
            self.analysis,
        )
        self.assertTrue(validation.passed, validation.errors)
        self.assertGreater(
            validation.checks["same_stock_overlap_rows_allowed"],
            0,
        )

    def test_wrong_dynamic_weight_fails_closed(self) -> None:
        bad = self.daily.copy()
        active_index = bad.index[bad["active_event_count"].gt(0)][0]
        bad.loc[active_index, "event_weight"] = 0.04
        validation = validate_research_artifacts(
            bad,
            self.constituents,
            self.analysis,
        )
        self.assertFalse(validation.passed)
        self.assertTrue(
            any("min(5%" in error for error in validation.errors)
        )

    def test_dropped_constituent_fails_closed(self) -> None:
        bad = self.constituents.iloc[1:].copy()
        validation = validate_research_artifacts(
            self.daily,
            bad,
            self.analysis,
        )
        self.assertFalse(validation.passed)
        self.assertTrue(
            any(
                "active_event_count" in error
                for error in validation.errors
            )
        )

    def test_bad_contribution_and_index_fail_closed(self) -> None:
        bad_constituents = self.constituents.copy()
        bad_constituents.loc[
            bad_constituents.index[0],
            "gross_contribution",
        ] += 0.01
        validation = validate_research_artifacts(
            self.daily,
            bad_constituents,
            self.analysis,
        )
        self.assertFalse(validation.passed)
        self.assertTrue(
            any("gross_contribution" in error for error in validation.errors)
        )
        bad_daily = self.daily.copy()
        bad_daily.loc[bad_daily.index[0], "gross_index"] += 0.01
        validation = validate_research_artifacts(
            bad_daily,
            self.constituents,
            self.analysis,
        )
        self.assertFalse(validation.passed)
        self.assertTrue(
            any("does not compound" in error for error in validation.errors)
        )

    def test_raw_open_cash_return_mismatch_fails_closed(self) -> None:
        bad = self.constituents.copy()
        bad.loc[
            bad.index[0],
            "gross_event_return",
        ] += 0.01
        bad.loc[
            bad.index[0],
            "gross_contribution",
        ] = (
            bad.loc[bad.index[0], "event_weight"]
            * bad.loc[bad.index[0], "gross_event_return"]
        )
        validation = validate_research_artifacts(
            self.daily,
            bad,
            self.analysis,
        )
        self.assertFalse(validation.passed)
        self.assertTrue(
            any(
                "raw opens and cumulative cash" in error
                for error in validation.errors
            )
        )

    def test_non_adjacent_market_interval_fails_closed(self) -> None:
        calendar = _research_benchmark(
            [
                "20250102",
                "20250103",
                "20250106",
                "20250107",
                "20250108",
                "20250109",
                "20250110",
            ]
        )
        calendar.loc[len(calendar)] = {
            "date": "20250104",
            "is_trade": 1,
            "symbol": "000300.SH",
            "open": 3500.0,
            "close": 3500.0,
            "pre_close": 3500.0,
        }
        validation = validate_research_artifacts(
            self.daily,
            self.constituents,
            self.analysis,
            calendar=calendar,
        )
        self.assertFalse(validation.passed)
        self.assertTrue(
            any(
                "adjacent benchmark" in error
                for error in validation.errors
            )
        )

    def test_portfolio_style_column_is_rejected(self) -> None:
        bad = self.constituents.copy()
        bad["shares"] = 100
        validation = validate_research_artifacts(
            self.daily,
            bad,
            self.analysis,
        )
        self.assertFalse(validation.passed)
        self.assertTrue(
            any("portfolio/trade/slot" in error for error in validation.errors)
        )


class ParquetAndManifestTests(unittest.TestCase):
    def test_benchmark_calendar_is_required(self) -> None:
        validation = validate_benchmark_frame(pd.DataFrame())
        self.assertFalse(validation.passed)
        self.assertTrue(
            any("required" in error for error in validation.errors)
        )

    def test_zstd_round_trip_and_hash_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reports = root / "reports"
            daily_path = reports / "research_daily.parquet"
            constituents_path = reports / "research_constituents.parquet"
            daily_metadata = write_parquet_verified(
                pd.DataFrame(
                    {
                        "mode": ["pre"],
                        "date": ["20250102"],
                    }
                ),
                daily_path,
            )
            constituent_metadata = write_parquet_verified(
                pd.DataFrame(
                    {
                        "mode": ["pre"],
                        "date": ["20250102"],
                        "event_id": ["event"],
                    }
                ),
                constituents_path,
            )
            files = {
                "reports/research_daily.parquet": {
                    **daily_metadata,
                    "path": "reports/research_daily.parquet",
                },
                "reports/research_constituents.parquet": {
                    **constituent_metadata,
                    "path": "reports/research_constituents.parquet",
                },
            }
            manifest = {
                "schema_version": "1.0.0",
                "analysis_schema_version": "3.0.0",
                "build_date": "20250110",
                "data_as_of": "20250110",
                "data_range": {
                    "research_start": "20210101",
                    "research_end": "20250110",
                },
                "row_count": 1,
                "default_parameters": {},
                "thresholds": {},
                "files": files,
            }
            validation = validate_manifest(manifest, data_dir=root)
            self.assertTrue(validation.passed, validation.errors)
            manifest["files"][
                "reports/research_daily.parquet"
            ]["sha256"] = "bad"
            validation = validate_manifest(manifest, data_dir=root)
            self.assertFalse(validation.passed)
            self.assertTrue(
                any("hash mismatch" in error for error in validation.errors)
            )

    def test_manifest_rejects_legacy_portfolio_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy = root / "reports" / "portfolio_daily.parquet"
            metadata = write_parquet_verified(
                pd.DataFrame({"x": [1]}),
                legacy,
            )
            manifest = {
                "schema_version": "1.0.0",
                "build_date": "20250110",
                "data_as_of": "20250110",
                "data_range": {},
                "row_count": 1,
                "default_parameters": {},
                "thresholds": {},
                "files": {
                    "reports/portfolio_daily.parquet": {
                        **metadata,
                        "path": "reports/portfolio_daily.parquet",
                    }
                },
            }
            validation = validate_manifest(manifest, data_dir=root)
            self.assertFalse(validation.passed)
            self.assertTrue(
                any(
                    "legacy portfolio artifacts" in error
                    for error in validation.errors
                )
            )


class ProductionQueryContractTests(unittest.TestCase):
    def test_help_exposes_research_commands_and_removes_portfolio_commands(
        self,
    ) -> None:
        completed = subprocess.run(
            [sys.executable, str(_production_query_path()), "--help"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("research", completed.stdout)
        self.assertIn("constituents", completed.stdout)
        self.assertNotIn("\n    backtest", completed.stdout)
        self.assertNotIn("\n    holdings", completed.stdout)

    def test_production_stored_research_validator_accepts_dev_schema(
        self,
    ) -> None:
        query = _production_query_module()
        events = pd.DataFrame(
            [_research_event("query-schema", "000001.SZ")]
        )
        _, daily, constituents = _analysis_with_artifacts(events)
        query._validate_stored_research(daily, constituents)

    def test_query_research_metrics_match_dev_annualization_and_drawdown(
        self,
    ) -> None:
        query = _production_query_module()
        daily = pd.DataFrame(
            {
                "date": ["20250102", "20250103"],
                "next_date": ["20250103", "20250106"],
                "gross_return": [-0.10, 0.0],
                "gross_index": [0.90, 0.90],
            }
        )
        metrics = query._research_series_metrics(
            daily,
            return_column="gross_return",
            index_column="gross_index",
        )
        self.assertAlmostEqual(
            metrics["annualized_compounded_change"],
            0.90 ** (252 / 2) - 1,
        )
        self.assertAlmostEqual(
            metrics["maximum_descriptive_index_drawdown"],
            -0.10,
        )

    def test_constituents_rejects_cost_overrides_before_loading_data(
        self,
    ) -> None:
        completed = subprocess.run(
            [
                sys.executable,
                str(_production_query_path()),
                "--dividend-tax-rate",
                "0.10",
                "constituents",
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 3)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "overrides are forbidden",
            payload["warnings"][0],
        )

    def test_query_selected_event_with_missing_date_fails_closed(
        self,
    ) -> None:
        query = _production_query_module()
        event = _research_event("missing-date", "000001.SZ")
        event["pre_entry_date"] = None
        with self.assertRaises(query.QueryDataError):
            query._research_constituent_intervals(
                pd.DataFrame([event]),
                market_dates=RESEARCH_CALENDAR,
                mode="pre",
                holding_days=1,
                costs=query.Costs(),
            )

    def test_stats_defaults_to_annual_two_percent_rule_summary(self) -> None:
        query = _production_query_module()
        events = pd.DataFrame(
            [
                _completed_t5_event("query-2024", "000001.SZ", year=2024),
                _completed_t5_event("query-2025", "000002.SZ", year=2025),
                _completed_t5_event(
                    "query-unselected",
                    "000003.SZ",
                    year=2025,
                    selected=False,
                ),
            ]
        )
        bundle = query.Bundle(
            events=events,
            benchmark=pd.DataFrame(),
            manifest={
                "data_as_of": "20260727",
                "thresholds": {
                    "pre_estimated_net_yield": 0.02,
                    "post_estimated_gross_yield": 0.02,
                },
            },
            data_dir=Path("."),
        )
        args = argparse.Namespace(
            start_date=None,
            end_date=None,
            mode="pre",
            holding_days=5,
            min_yield=None,
            include_ineligible=False,
        )
        payload = {
            "metadata": {},
            "assumptions": {
                "event_mean_confidence_interval": {"random_seed": 1},
                "calendar_time_research": {},
                "event_return_series": {
                    "gross": {},
                    "tax_adjusted_before_trading_cost": {},
                    "net": {},
                },
            },
            "historical_event_stats": [],
            "warnings": [],
        }
        query.run_stats(payload, bundle, args, query.Costs())
        expected_keys = {
            "mode",
            "period",
            "holding_days",
            "event_count",
            "gross_mean",
            "net_mean",
            "net_median",
            "net_std",
            "net_win_rate",
            "net_q05",
            "net_q25",
            "net_q75",
            "net_q95",
            "net_min",
            "net_max",
        }
        self.assertEqual(
            [row["period"] for row in payload["historical_event_stats"]],
            ["2024", "2025", "all"],
        )
        self.assertTrue(
            all(
                set(row) == expected_keys
                for row in payload["historical_event_stats"]
            )
        )
        self.assertEqual(payload["historical_event_stats"][-1]["event_count"], 2)
        self.assertNotIn(
            "event_mean_confidence_interval",
            payload["assumptions"],
        )
        self.assertEqual(
            payload["metadata"]["filters"]["selection_policy"],
            "mode_default_rule",
        )

        args.min_yield = 0.01
        explicit_payload = {
            "metadata": {},
            "assumptions": {},
            "historical_event_stats": [],
            "warnings": [],
        }
        query.run_stats(explicit_payload, bundle, args, query.Costs())
        self.assertEqual(
            explicit_payload["historical_event_stats"][-1]["event_count"],
            3,
        )
        self.assertEqual(
            explicit_payload["metadata"]["filters"]["selection_policy"],
            "explicit_min_yield_replaces_default_rule",
        )


def run_real_api_smoke() -> None:
    """Perform small authenticated reads only when explicitly requested."""

    if not os.getenv("PANDA_DATA_USERNAME") or not os.getenv(
        "PANDA_DATA_PASSWORD"
    ):
        raise DividendArbError(
            "real API smoke requires PANDA_DATA_USERNAME and "
            "PANDA_DATA_PASSWORD"
        )
    client = PandadataClient(retries=1)
    cash = client.cash_dividends("20250101", "20250110")
    dividends = client.dividend_types("20250101", "20250110")
    calendar = client.trade_calendar("20250101", "20250110")
    if not all(
        isinstance(frame, pd.DataFrame)
        for frame in (cash, dividends, calendar)
    ):
        raise DividendArbError("Pandadata smoke returned a non-DataFrame")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live-smoke",
        "--real-api",
        dest="live_smoke",
        action="store_true",
        help="After unit tests, run small authenticated Pandadata reads.",
    )
    args, unittest_args = parser.parse_known_args(argv)
    suite = unittest.defaultTestLoader.loadTestsFromModule(
        sys.modules[__name__]
    )
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if not result.wasSuccessful():
        return 1
    if args.live_smoke:
        run_real_api_smoke()
        print("real Pandadata smoke: PASS")
    del unittest_args
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
