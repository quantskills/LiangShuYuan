from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sector_group_pocket_pivot.config import load_config
from sector_group_pocket_pivot.pipeline import run_scan

DEFAULTS = load_config(Path(__file__).parents[2] / "config" / "defaults.yml")


def _bars() -> tuple[pd.DataFrame, pd.DataFrame]:
    dates = pd.bdate_range("2026-01-01", "2026-08-12")
    sectors = {f"S{i:02d}": "801730" for i in range(8)}
    sectors.update({f"O{i:02d}": "801740" for i in range(12)})
    raw: list[dict[str, object]] = []
    adjusted: list[dict[str, object]] = []
    for symbol in sectors:
        is_signal = symbol in {"S00", "S01", "S02"}
        for position, date in enumerate(dates):
            close = 100.0 if position % 2 == 0 else 100.1
            if date == dates[-1] and is_signal:
                close = 102.5
            open_ = 100.0 if date == dates[-1] and is_signal else 100.2
            high = close + 0.2
            low = 99.6 if not is_signal or date != dates[-1] else 100.0
            volume = 130.0 if date == dates[-1] and is_signal else 100.0
            amount = 50_000_000.0
            row = {
                "date": date,
                "symbol": symbol,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
            }
            adjusted.append(row)
            raw.append(
                {
                    **row,
                    "pre_close": 100.0,
                    "volume": volume,
                    "amount": amount,
                    "trade_status": 0,
                    "limit_up": 120.0,
                    "limit_down": 80.0,
                }
            )
    return pd.DataFrame(raw), pd.DataFrame(adjusted)


@dataclass
class OfflineGateway:
    def scan_inputs(self, analysis_date: str) -> dict[str, pd.DataFrame]:
        raw, adjusted = _bars()
        symbols = sorted(raw["symbol"].unique())
        return {
            "calendar": pd.DataFrame(
                {"nature_date": pd.bdate_range("2026-01-01", analysis_date), "is_trade": True}
            ),
            "trade_list": pd.DataFrame({"date": analysis_date, "symbol": symbols}),
            "details": pd.DataFrame(
                {"symbol": symbols, "listed_date": "2020-01-01", "de_listed_date": None}
            ),
            "status_changes": pd.DataFrame(),
            "raw_bars": raw,
            "adjusted_bars": adjusted,
            "memberships": pd.DataFrame(
                [
                    {
                        "stock_symbol": symbol,
                        "l2_code": code,
                        "l2_name": "Sector " + code,
                        "in_date": "2020-01-01",
                        "out_date": None,
                    }
                    for symbol, code in {
                        **{f"S{i:02d}": "801730" for i in range(8)},
                        **{f"O{i:02d}": "801740" for i in range(12)},
                    }.items()
                ]
            ),
        }


def test_fixture_pipeline_produces_expected_state() -> None:
    result = run_scan("20260812", gateway=OfflineGateway(), config=DEFAULTS)
    sector = next(item for item in result.sectors if item.sector_code == "801730")
    assert sector.state.value == "DAILY_GROUP_RESONANCE"
    assert sector.pocket_pivot_count == 3


def test_insufficient_data_and_no_signal_runs_are_explicit() -> None:
    result = run_scan("20260812", gateway=OfflineGateway(), config=DEFAULTS)
    assert all(item.state.value != "INSUFFICIENT_DATA" for item in result.sectors)
    assert next(item for item in result.sectors if item.sector_code == "801730").market_rate == 0.0

    insufficient = OfflineGateway()
    original_insufficient = insufficient.scan_inputs

    def insufficient_inputs(date: str) -> dict[str, pd.DataFrame]:
        values = original_insufficient(date)
        values["memberships"] = (
            values["memberships"]
            .loc[
                ~(
                    (values["memberships"]["l2_code"] == "801730")
                    & (values["memberships"]["stock_symbol"] == "S07")
                )
            ]
            .copy()
        )
        return values

    insufficient.scan_inputs = insufficient_inputs  # type: ignore[method-assign]
    insufficient_result = run_scan("20260812", gateway=insufficient, config=DEFAULTS)
    assert (
        next(
            item for item in insufficient_result.sectors if item.sector_code == "801730"
        ).state.value
        == "INSUFFICIENT_DATA"
    )

    no_signal = OfflineGateway()
    original = no_signal.scan_inputs

    def inputs(date: str) -> dict[str, pd.DataFrame]:
        values = original(date)
        values["raw_bars"] = values["raw_bars"].copy()
        values["adjusted_bars"] = values["adjusted_bars"].copy()
        values["raw_bars"].loc[values["raw_bars"]["date"] == pd.Timestamp(date), "volume"] = 100.0
        values["adjusted_bars"].loc[
            values["adjusted_bars"]["date"] == pd.Timestamp(date), "close"
        ] = 100.1
        signal_day = values["raw_bars"]["date"] == pd.Timestamp(date)
        for column in ("open", "high", "low", "close"):
            values["raw_bars"].loc[signal_day, column] = (
                values["adjusted_bars"].loc[signal_day, column].to_numpy()
            )
        return values

    no_signal.scan_inputs = inputs  # type: ignore[method-assign]
    no_signal_result = run_scan("20260812", gateway=no_signal, config=DEFAULTS)
    assert all(item.state.value == "NO_SIGNAL" for item in no_signal_result.sectors)


def test_fixture_pipeline_derives_three_day_diffusion_and_leader_proxy() -> None:
    class DiffusionGateway(OfflineGateway):
        def scan_inputs(self, analysis_date: str) -> dict[str, pd.DataFrame]:
            values = super().scan_inputs(analysis_date)
            dates = pd.bdate_range("2026-01-01", analysis_date)
            raw = values["raw_bars"].copy()
            adjusted = values["adjusted_bars"].copy()

            def set_signal(symbol: str, date: pd.Timestamp) -> None:
                mask = raw["symbol"].eq(symbol) & raw["date"].eq(date)
                raw.loc[mask, ["open", "high", "low", "close", "volume"]] = [
                    100.0,
                    102.7,
                    100.0,
                    102.5,
                    130.0,
                ]
                adjusted.loc[mask, ["open", "high", "low", "close"]] = [100.0, 102.7, 100.0, 102.5]

            # Move two of the original final-day signals to the two prior
            # trading days and add one final-day signal.
            for symbol in ("S00", "S01"):
                final = raw["symbol"].eq(symbol) & raw["date"].eq(dates[-1])
                raw.loc[final, ["open", "high", "low", "close", "volume"]] = [
                    100.2,
                    100.3,
                    99.6,
                    100.1,
                    100.0,
                ]
                adjusted.loc[final, ["open", "high", "low", "close"]] = [100.2, 100.3, 99.6, 100.1]
            set_signal("S00", dates[-3])
            set_signal("S01", dates[-2])
            set_signal("S02", dates[-1])
            set_signal("S03", dates[-1])
            values["raw_bars"] = raw
            values["adjusted_bars"] = adjusted
            return values

    result = run_scan("20260812", gateway=DiffusionGateway(), config=DEFAULTS)
    sector = next(item for item in result.sectors if item.sector_code == "801730")
    assert sector.state.value == "THREE_DAY_DIFFUSION"
    assert (sector.three_day_sector_unique, sector.new_1, sector.new_2, sector.new_3) == (
        4,
        1,
        1,
        2,
    )
    assert sector.liquidity_leader_proxy is False


def test_three_day_diffusion_excludes_signal_day_failing_risk_gate() -> None:
    class HistoricalRiskStatusGateway(OfflineGateway):
        def scan_inputs(self, analysis_date: str) -> dict[str, pd.DataFrame]:
            values = super().scan_inputs(analysis_date)
            dates = pd.bdate_range("2026-01-01", analysis_date)
            values["status_changes"] = pd.DataFrame(
                [
                    {"symbol": "S00", "change_date": dates[-3], "type": "ADD", "description": "ST"},
                    {
                        "symbol": "S00",
                        "change_date": dates[-2],
                        "type": "REMOVE",
                        "description": "解除ST",
                    },
                ]
            )
            return values

    result = run_scan("20260812", gateway=HistoricalRiskStatusGateway(), config=DEFAULTS)
    sector = next(item for item in result.sectors if item.sector_code == "801730")
    assert sector.three_day_sector_unique == 3


def test_fixture_pipeline_reports_corporate_action_mismatch() -> None:
    class MismatchGateway(OfflineGateway):
        def scan_inputs(self, analysis_date: str) -> dict[str, pd.DataFrame]:
            values = super().scan_inputs(analysis_date)
            adjusted = values["adjusted_bars"].copy()
            adjusted.loc[adjusted["symbol"].eq("S00"), "high"] *= 1.01
            values["adjusted_bars"] = adjusted
            return values

    result = run_scan("20260812", gateway=MismatchGateway(), config=DEFAULTS)
    assert result.quality_metrics["corporate_action_mismatches"] == 1
    assert {record["S00"] for record in result.stock_rejections if "S00" in record} == {
        "CORPORATE_ACTION_MISMATCH"
    }


from sector_group_pocket_pivot.pipeline import RangeCache
from sector_group_pocket_pivot.pipeline import run_scan as _run_scan_direct


def test_range_cache_serves_multiple_dates_without_repeated_pulls() -> None:
    """RangeCache.scan_inputs 对多个日期复用同一份数据，不重复请求。"""
    base = OfflineGateway()
    first = base.scan_inputs("20260812")
    # 合并两天的 trade_list
    second = base.scan_inputs("20260811")
    cache = RangeCache(
        calendar=first["calendar"],
        trade_list=pd.concat([
            second["trade_list"],
            first["trade_list"],
        ], ignore_index=True),
        details=first["details"],
        status_changes=first["status_changes"],
        memberships=first["memberships"],
        raw_bars=first["raw_bars"],
        adjusted_bars=first["adjusted_bars"],
    )
    result_1 = _run_scan_direct("20260811", gateway=cache, config=DEFAULTS)
    result_2 = _run_scan_direct("20260812", gateway=cache, config=DEFAULTS)
    assert result_1.analysis_date == "2026-08-11"
    assert result_2.analysis_date == "2026-08-12"
    sector_2 = next(s for s in result_2.sectors if s.sector_code == "801730")
    assert sector_2.state.value == "DAILY_GROUP_RESONANCE"
