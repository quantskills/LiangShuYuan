from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from sector_group_pocket_pivot.config import load_config
from sector_group_pocket_pivot.models import BaseResult, PivotContext
from sector_group_pocket_pivot.scoring import grade_for_total, interpolate_score, score_pivot

DEFAULTS = Path(__file__).parents[2] / "config" / "defaults.yml"


@pytest.fixture
def scoring_context() -> PivotContext:
    rows = []
    for index in range(40):
        amount = 100.0 + index
        rows.append(
            {
                "date": pd.Timestamp("2026-01-01") + pd.Timedelta(days=index),
                "symbol": "000001.SZ",
                "adjusted_open": 100.0,
                "adjusted_high": 102.0,
                "adjusted_low": 99.0,
                "adjusted_close": 101.0,
                "adjusted_return": 0.01 if index % 2 else -0.01,
                "raw_volume": 100.0 + index,
                "raw_amount": amount,
                "prior_volume_ma20": 100.0,
                "prior_amount_ma20": 110.0,
                "close_location": 2 / 3,
                "body_gain": 0.01,
                "upper_shadow_ratio": 0.1,
                "ma10": 100.0,
                "ma20": 100.0,
            }
        )
    rows.append(
        {
            "date": pd.Timestamp("2026-02-10"),
            "symbol": "000001.SZ",
            "adjusted_open": 100.0,
            "adjusted_high": 104.0,
            "adjusted_low": 99.0,
            "adjusted_close": 103.0,
            "adjusted_return": 0.02,
            "raw_volume": 200.0,
            "raw_amount": 250.0,
            "prior_volume_ma20": 100.0,
            "prior_amount_ma20": 110.0,
            "close_location": 0.8,
            "body_gain": 0.03,
            "upper_shadow_ratio": 0.1,
            "ma10": 100.0,
            "ma20": 100.0,
        }
    )
    panel = pd.DataFrame(rows)
    return PivotContext(
        panel=panel,
        analysis_index=40,
        base=BaseResult(
            window=40,
            base_high=102.0,
            base_low=98.0,
            base_range=4 / 98,
            contraction_conditions=3,
            normalized_slope=0.0,
            valid=True,
            diagnostics={
                "atr_ratio": 0.8,
                "volatility_ratio": 0.9,
                "intraday_range_ratio": 0.7,
                "latest_range_ratio": 0.5,
            },
        ),
        rules=load_config(DEFAULTS),
        symbol="000001.SZ",
    )


def test_interpolation_matches_approved_nodes() -> None:
    nodes = ((1.0, 50.0), (1.2, 70.0), (1.5, 90.0), (2.0, 100.0))
    assert interpolate_score(1.2, nodes) == 70.0
    assert interpolate_score(1.35, nodes) == pytest.approx(80.0)
    assert interpolate_score(3.0, nodes) == 100.0


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [(1.35, 62.5), (1.75, 87.5)],
)
def test_prior_volume_interpolation_matches_intermediate_approved_boundaries(
    ratio: float, expected: float
) -> None:
    nodes = ((1.2, 50.0), (1.5, 75.0), (2.0, 100.0))

    assert interpolate_score(ratio, nodes) == pytest.approx(expected)


def test_prior_volume_ratio_uses_separate_mapping(scoring_context: PivotContext) -> None:
    scoring_context.panel.loc[40, "raw_volume"] = 200.0
    scoring_context.panel.loc[40, "prior_volume_ma20"] = 200.0 / 1.75
    scoring_context.panel.loc[0:39, "raw_volume"] = 100.0
    scoring_context.panel.loc[0:39, "adjusted_return"] = -0.01

    result = score_pivot(scoring_context)

    assert result.volume_strength == pytest.approx(0.60 * 100.0 + 0.40 * 87.5)


def test_interpolation_handles_peaked_nodes_and_clamps() -> None:
    nodes = ((0.0, 0.0), (1.0, 100.0), (2.0, 0.0))
    assert interpolate_score(-1.0, nodes) == 0.0
    assert interpolate_score(0.5, nodes) == 50.0
    assert interpolate_score(1.5, nodes) == 50.0
    assert interpolate_score(3.0, nodes) == 0.0


def test_score_uses_all_approved_components_and_weights(scoring_context: PivotContext) -> None:
    result = score_pivot(scoring_context)

    assert result.volume_strength == pytest.approx(91.971014)
    assert result.close_quality == pytest.approx(81.0)
    assert result.base_contraction == pytest.approx(83.125)
    assert result.position_quality == pytest.approx(63.0)
    assert result.liquidity_quality == pytest.approx(100.0)
    expected = (
        0.30 * result.volume_strength
        + 0.25 * result.close_quality
        + 0.20 * result.base_contraction
        + 0.15 * result.position_quality
        + 0.10 * result.liquidity_quality
    )
    assert result.total == round(expected, 6)
    assert result.display_total == round(expected, 2)


@pytest.mark.parametrize(
    ("total", "grade"),
    [(80.0, "A"), (65.0, "B"), (50.0, "C"), (49.999999, "WEAK")],
)
def test_grade_boundaries(total: float, grade: str) -> None:
    assert grade_for_total(total) == grade


def test_negative_ma_extensions_receive_zero_extension_score(scoring_context: PivotContext) -> None:
    scoring_context.panel.loc[40, "ma10"] = 110.0
    scoring_context.panel.loc[40, "ma20"] = 110.0
    result = score_pivot(scoring_context)
    assert result.position_quality == pytest.approx(70.0)


def test_liquidity_requires_twenty_history_observations(scoring_context: PivotContext) -> None:
    context = replace(scoring_context, panel=scoring_context.panel.iloc[:15].copy())
    context = replace(context, analysis_index=14)
    result = score_pivot(context)
    assert result.liquidity_quality == 0.0
