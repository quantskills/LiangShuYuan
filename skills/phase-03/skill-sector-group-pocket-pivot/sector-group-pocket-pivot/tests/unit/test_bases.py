from pathlib import Path

import pandas as pd
import pytest
from sector_group_pocket_pivot.bases import evaluate_candidate, find_longest_base
from sector_group_pocket_pivot.config import load_config

FIXTURE = Path(__file__).parents[1] / "fixtures" / "base_cases.csv"
DEFAULTS = Path(__file__).parents[2] / "config" / "defaults.yml"
STRICT_DEFAULTS = Path(__file__).parents[2] / "config" / "defaults.strict.bak.yml"


@pytest.fixture
def defaults_path() -> Path:
    return DEFAULTS


def load_case(case: str) -> pd.DataFrame:
    frame = pd.read_csv(FIXTURE, parse_dates=["date"])
    return frame.loc[frame["case"] == case].drop(columns="case").reset_index(drop=True)


@pytest.fixture
def base_panel() -> pd.DataFrame:
    return load_case("valid_40")


@pytest.fixture
def base_panel_15() -> pd.DataFrame:
    return load_case("valid_15")


def test_selects_longest_valid_window(base_panel: pd.DataFrame, defaults_path: Path) -> None:
    result = find_longest_base(
        base_panel, base_panel["date"].max(), load_config(defaults_path).base
    )
    assert result.valid is True
    assert result.length == 40
    assert result.end_date < base_panel["date"].max()


def test_odd_window_excludes_middle_only_from_half_comparison(
    base_panel_15: pd.DataFrame, defaults_path: Path
) -> None:
    result = find_longest_base(
        base_panel_15, base_panel_15["date"].max(), load_config(defaults_path).base
    )
    assert result.diagnostics["front_count"] == 7
    assert result.diagnostics["back_count"] == 7
    assert result.diagnostics["base_count"] == 15


def test_no_base_keeps_all_candidate_reasons() -> None:
    panel = load_case("no_base")
    result = find_longest_base(panel, panel["date"].max(), load_config(DEFAULTS).base)
    assert result.valid is False
    assert result.length is None
    assert result.validity_reasons
    assert result.diagnostics["candidates"]


@pytest.mark.parametrize(
    "case, expected_reason",
    [
        ("zero_denominator", "ZERO_DENOMINATOR"),
        ("missing_row", "INSUFFICIENT_COVERAGE"),
        ("accelerating", "THREE_RETURN_LIMIT"),
        ("downtrend", "MA20_SLOPE"),
    ],
)
def test_edge_case_records_specific_reason(case: str, expected_reason: str) -> None:
    panel = load_case(case)
    rules = load_config(STRICT_DEFAULTS).base
    result = find_longest_base(panel, panel["date"].max(), rules)
    if case == "zero_denominator":
        assert result.valid is True
        assert result.diagnostics["volatility_ratio"] == 1.0
    else:
        candidate = evaluate_candidate(panel, panel["date"].max(), 40, rules)
        assert expected_reason in candidate.validity_reasons


def test_evaluate_candidate_uses_only_rows_before_analysis_date() -> None:
    panel = load_case("valid_40")
    analysis_date = panel["date"].max()
    result = evaluate_candidate(panel, analysis_date, 40, load_config(DEFAULTS).base)
    assert result.end_date == panel["date"].iloc[-2]
    assert result.diagnostics["analysis_date"] == analysis_date


def test_supplied_expected_dates_preserve_missing_positions() -> None:
    panel = load_case("valid_40").drop(index=[5, 10, 15, 20, 25]).reset_index(drop=True)
    expected_dates = pd.date_range("2026-02-01", periods=41, freq="D")
    result = evaluate_candidate(
        panel,
        "2026-03-14",
        40,
        load_config(DEFAULTS).base,
        expected_market_dates=expected_dates,
    )
    assert result.diagnostics["base_count"] == 40
    assert result.diagnostics["ohlc_count"] == 35
    assert result.diagnostics["return_count"] < result.diagnostics["base_count"]
    assert "INSUFFICIENT_COVERAGE" in result.validity_reasons


def test_missing_expected_date_is_not_compressed_into_a_return() -> None:
    panel = load_case("valid_15").drop(index=3).reset_index(drop=True)
    expected_dates = pd.date_range("2026-02-01", periods=15, freq="D")
    result = evaluate_candidate(
        panel,
        "2026-02-16",
        15,
        load_config(DEFAULTS).base,
        expected_market_dates=expected_dates,
    )
    assert result.diagnostics["front_dates"][-1] == pd.Timestamp("2026-02-07")
    assert result.diagnostics["back_dates"][0] == pd.Timestamp("2026-02-09")
    assert result.diagnostics["return_count"] == 12


def test_missing_interior_position_invalidates_multiday_returns() -> None:
    panel = load_case("valid_40").loc[lambda frame: frame["date"] != "2026-03-10"]
    expected_dates = pd.date_range("2026-02-01", periods=41, freq="D")
    result = evaluate_candidate(
        panel,
        "2026-03-14",
        40,
        load_config(DEFAULTS).base,
        expected_market_dates=expected_dates,
    )

    assert result.diagnostics["ohlc_count"] / result.diagnostics["base_count"] > 0.90
    assert pd.isna(result.diagnostics["five_return"])
    assert result.diagnostics["three_return_count"] == 33


def test_without_expected_dates_uses_observed_dates_not_daily_calendar() -> None:
    panel = load_case("valid_40").drop(index=10).reset_index(drop=True)
    result = evaluate_candidate(panel, "2026-03-14", 41, load_config(DEFAULTS).base)
    assert result.validity_reasons == ("INSUFFICIENT_COVERAGE",)
    assert result.diagnostics["base_count"] == 40


def test_invalid_40_day_candidate_falls_back_to_shorter_base() -> None:
    full = load_case("valid_40")
    panel = full.iloc[10:].reset_index(drop=True)
    result = find_longest_base(
        panel,
        "2026-03-14",
        load_config(DEFAULTS).base,
        expected_market_dates=pd.date_range("2026-02-01", periods=41, freq="D"),
    )
    assert result.valid is True
    assert result.length == 30
