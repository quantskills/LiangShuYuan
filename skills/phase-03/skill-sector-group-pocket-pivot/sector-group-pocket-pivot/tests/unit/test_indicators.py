import pandas as pd
import pytest
from sector_group_pocket_pivot.indicators import add_indicators


def test_true_range_uses_previous_adjusted_close() -> None:
    panel = pd.DataFrame(
        {
            "symbol": ["A"] * 3,
            "date": pd.date_range("2026-01-01", periods=3),
            "adjusted_open": [10, 12, 11],
            "adjusted_high": [11, 13, 12],
            "adjusted_low": [9, 11, 10],
            "adjusted_close": [10, 12, 11],
            "raw_volume": [100, 200, 150],
            "raw_amount": [1e8, 2e8, 1.5e8],
        }
    )

    result = add_indicators(panel, atr_window=2)

    assert result.loc[1, "adjusted_return"] == pytest.approx(0.2)
    assert result.loc[1, "true_range"] == 3.0
    assert pd.isna(result.loc[1, "atr20"])
    assert pd.isna(result.loc[0, "atr20_percent_prior"])


def test_prior_liquidity_means_exclude_current_row() -> None:
    dates = pd.date_range("2026-01-01", periods=22)
    panel = pd.DataFrame(
        {
            "symbol": ["A"] * 22,
            "date": dates,
            "adjusted_open": [10] * 22,
            "adjusted_high": [11] * 22,
            "adjusted_low": [9] * 22,
            "adjusted_close": [10] * 22,
            "raw_volume": [100] * 20 + [200, 10000],
            "raw_amount": [1e8] * 20 + [2e8, 1e10],
        }
    )

    result = add_indicators(panel, atr_window=2)

    assert result.loc[20, "prior_volume_ma20"] == 100.0
    assert result.loc[20, "prior_amount_ma20"] == 1e8
    assert result.loc[21, "prior_volume_ma20"] == 105.0
    assert result.loc[21, "prior_amount_ma20"] == 1.05e8


def test_bar_shape_indicators_are_defined_and_bounded() -> None:
    panel = pd.DataFrame(
        {
            "symbol": ["A"] * 2,
            "date": pd.date_range("2026-01-01", periods=2),
            "adjusted_open": [10, 11],
            "adjusted_high": [11, 14],
            "adjusted_low": [9, 10],
            "adjusted_close": [10, 13],
            "raw_volume": [100, 200],
            "raw_amount": [1e8, 2e8],
        }
    )

    result = add_indicators(panel, atr_window=2)

    assert result.loc[1, "intraday_range"] == 0.4
    assert result.loc[1, "close_location"] == 0.75
    assert result.loc[1, "body_gain"] == 2 / 11
    assert result.loc[1, "upper_shadow_ratio"] == 0.25
    assert result["close_location"].between(0, 1).all()
    assert result["upper_shadow_ratio"].between(0, 1).all()
