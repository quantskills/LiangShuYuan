import pandas as pd
import pytest

from market_breadth.indicators.changes import add_change_metrics, trailing_percentile


def breadth_fixture() -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=21)
    return pd.DataFrame(
        {
            "date": dates,
            "universe": "all_a",
            "ma_window": 5,
            "breadth": [0.5 + index * 0.01 for index in range(21)],
        }
    )


def test_percentile_uses_only_prior_observations() -> None:
    series = pd.Series(
        [0.1, 0.2, 0.3, 0.4], index=pd.date_range("2026-01-01", periods=4)
    )
    got = trailing_percentile(series, window=3)
    assert pd.isna(got.iloc[2])
    assert got.iloc[3] == 1.0


@pytest.mark.parametrize("window", [0, -1])
def test_percentile_rejects_non_positive_window(window: int) -> None:
    with pytest.raises(ValueError, match="window must be a positive integer"):
        trailing_percentile(pd.Series([0.1, 0.2]), window=window)


def test_change_metrics_use_trading_rows() -> None:
    got = add_change_metrics(breadth_fixture(), windows=(5, 20))
    assert got.iloc[20]["breadth_change_20d"] == pytest.approx(
        got.iloc[20]["breadth"] - got.iloc[0]["breadth"]
    )
    assert got.iloc[20]["breadth_slope_5d"] == pytest.approx(
        got.iloc[20]["breadth_change_5d"] / 5
    )


def test_change_metrics_add_prior_only_speed_percentile() -> None:
    frame = pd.DataFrame(
        {
            "date": pd.date_range("2025-01-01", periods=251),
            "universe": "all_a",
            "ma_window": 5,
            "breadth": [0.5 + index * 0.001 for index in range(251)],
        }
    )
    got = add_change_metrics(frame, windows=(5, 20))
    assert pd.isna(got.iloc[249]["breadth_percentile"])
    assert pd.isna(got.iloc[250]["breadth_change_5d_percentile"])
    assert got.iloc[250]["breadth_percentile"] == pytest.approx(1.0)


def test_change_metrics_accept_custom_percentile_window() -> None:
    frame = pd.DataFrame(
        {
            "date": pd.date_range("2025-01-01", periods=4),
            "universe": "all_a",
            "ma_window": 5,
            "breadth": [0.1, 0.2, 0.3, 0.4],
        }
    )
    got = add_change_metrics(frame, windows=(5,), percentile_window=3)
    assert pd.isna(got.iloc[2]["breadth_percentile"])
    assert got.iloc[3]["breadth_percentile"] == pytest.approx(1.0)


def test_change_metrics_requires_five_day_window() -> None:
    with pytest.raises(ValueError, match="must include window 5"):
        add_change_metrics(breadth_fixture(), windows=(20,))


def test_change_metrics_rejects_duplicate_group_date_keys() -> None:
    frame = pd.concat([breadth_fixture(), breadth_fixture().iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="duplicate change metric keys"):
        add_change_metrics(frame, windows=(5, 20))
