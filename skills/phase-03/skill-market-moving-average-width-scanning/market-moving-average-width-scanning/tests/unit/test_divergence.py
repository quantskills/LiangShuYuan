import numpy as np
import pandas as pd
import pytest

from market_breadth.errors import DataContractError
from market_breadth.indicators.divergence import (
    add_index_features,
    add_divergence_metrics,
    detect_divergence,
)


def test_rising_index_and_falling_breadth_is_negative_divergence() -> None:
    row = detect_divergence(
        index_return_20d=0.062,
        breadth_change_20d=-0.17,
        index_new_high_60d=False,
        breadth_peak_gap=0.0,
    )
    assert row.direction == "index_up_breadth_down"
    assert row.active is True


def test_falling_index_and_rising_breadth_is_positive_divergence() -> None:
    row = detect_divergence(
        index_return_20d=-0.04,
        breadth_change_5d=0.08,
        index_new_high_60d=False,
        breadth_peak_gap=0.0,
    )
    assert row.direction == "index_down_breadth_up"


def test_index_features_are_grouped_and_prior_highs_are_lagged() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a"] * 4 + ["b"] * 4,
            "date": list(pd.date_range("2026-01-01", periods=4)) * 2,
            "close": [10.0, 11.0, 10.0, 12.0, 20.0, 19.0, 21.0, 20.0],
        }
    )
    got = add_index_features(frame)
    assert got.iloc[3]["return_1d"] == pytest.approx(0.2)
    assert bool(got.iloc[3]["new_high_20d"]) is False
    assert pd.isna(got.iloc[0]["return_1d"])
    assert got.iloc[2]["drawdown"] == pytest.approx(-1 / 11)


def test_index_features_use_converted_numeric_close() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a", "a"],
            "date": pd.date_range("2026-01-01", periods=2),
            "close": ["10.0", "11.0"],
        }
    )
    got = add_index_features(frame)
    assert got.iloc[1]["return_1d"] == pytest.approx(0.1)


def test_index_features_reject_invalid_close_string() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a"],
            "date": ["2026-01-01"],
            "close": ["not-a-number"],
        }
    )
    with pytest.raises(DataContractError, match="close"):
        add_index_features(frame)


@pytest.mark.parametrize("close", [True, False, 0, -1, "0"])
def test_index_features_reject_boolean_and_non_positive_close(close: object) -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a"],
            "date": ["2026-01-01"],
            "close": [close],
        }
    )
    with pytest.raises(DataContractError, match="close"):
        add_index_features(frame)


def test_new_high_with_breadth_below_peak_is_negative_divergence() -> None:
    row = detect_divergence(
        index_return_20d=0.005,
        breadth_change_20d=-0.001,
        index_new_high_60d=True,
        breadth_peak_gap=-0.08,
    )
    assert row.direction == "index_up_breadth_down"
    assert row.active is True


def test_limited_index_change_with_rapid_breadth_expansion_is_detected() -> None:
    row = detect_divergence(
        index_return_20d=0.01,
        breadth_change_5d=0.20,
        breadth_change_20d=0.01,
        index_new_high_60d=False,
        breadth_peak_gap=0.02,
    )
    assert row.direction == "index_limited_breadth_up"
    assert row.active is True


def test_strength_requires_both_percentiles() -> None:
    one = detect_divergence(
        index_return_20d=0.06,
        breadth_change_20d=-0.10,
        index_return_percentile=0.99,
    )
    both = detect_divergence(
        index_return_20d=0.06,
        breadth_change_20d=-0.10,
        index_return_percentile=0.99,
        breadth_change_percentile=0.01,
    )
    assert one.strength == 0.0
    assert both.strength == pytest.approx(0.49)


def test_nan_20d_breadth_change_falls_back_to_valid_5d_change() -> None:
    row = detect_divergence(
        index_return_20d=-0.04,
        breadth_change_5d=0.08,
        breadth_change_20d=np.nan,
    )
    assert row.direction == "index_down_breadth_up"


def test_index_features_normalize_dates_before_chronological_sort() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a", "a", "a"],
            "date": ["2026-01-10", "2026-01-02", "2026-01-01"],
            "close": [12.0, 11.0, 10.0],
        }
    )

    got = add_index_features(frame)

    assert got["date"].tolist() == [
        pd.Timestamp("2026-01-01"),
        pd.Timestamp("2026-01-02"),
        pd.Timestamp("2026-01-10"),
    ]
    assert got["close"].tolist() == [10.0, 11.0, 12.0]
    assert got.iloc[1]["return_1d"] == pytest.approx(0.1)


def test_divergence_metrics_normalize_dates_before_chronological_percentiles() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a", "a", "a"],
            "date": ["2026-01-10", "2026-01-02", "2026-01-01"],
            "index_return_20d": [0.3, 0.2, 0.1],
            "breadth_change_5d": [-0.3, -0.2, -0.1],
        }
    )

    got = add_divergence_metrics(frame, percentile_window=1)

    assert got["date"].tolist() == [
        pd.Timestamp("2026-01-01"),
        pd.Timestamp("2026-01-02"),
        pd.Timestamp("2026-01-10"),
    ]
    assert got["index_return_20d"].tolist() == [0.1, 0.2, 0.3]
    assert got.iloc[2]["index_return_20d_percentile"] == pytest.approx(1.0)


def test_divergence_metrics_fall_back_per_row_when_20d_change_is_nan() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a", "a", "a"],
            "date": pd.date_range("2026-01-01", periods=3),
            "index_return_20d": [0.1, 0.2, 0.3],
            "breadth_change_5d": [-0.3, -0.2, -0.1],
            "breadth_change_20d": [np.nan, -0.2, -0.1],
        }
    )

    got = add_divergence_metrics(frame, percentile_window=1)

    assert got.iloc[0]["breadth_change_20d"] == pytest.approx(-0.3)


@pytest.mark.parametrize("value", [True, False, -0.01, 1.01, np.nan, "0.5"])
def test_percentile_inputs_are_strictly_validated(value: object) -> None:
    with pytest.raises(DataContractError, match="percentile"):
        detect_divergence(
            index_return_20d=0.06,
            breadth_change_20d=-0.10,
            index_return_percentile=value,
            breadth_change_percentile=0.1,
        )


@pytest.mark.parametrize("value", [True, False, 0, -1, 1.5, "2"])
def test_duration_is_a_positive_integer(value: object) -> None:
    with pytest.raises(DataContractError, match="duration"):
        detect_divergence(duration=value)  # type: ignore[arg-type]


def test_divergence_metrics_compute_prior_only_percentiles_end_to_end() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a"] * 4,
            "date": pd.date_range("2026-01-01", periods=4),
            "index_return_20d": [0.1, 0.2, 0.3, 0.4],
            "breadth_change_5d": [-0.4, -0.3, -0.2, -0.1],
        }
    )
    got = add_divergence_metrics(frame, percentile_window=2)
    assert pd.isna(got.iloc[1]["index_return_20d_percentile"])
    assert got.iloc[2]["index_return_20d_percentile"] == pytest.approx(1.0)
    assert pd.isna(got.iloc[1]["breadth_change_percentile"])
    assert got.iloc[2]["breadth_change_percentile"] == pytest.approx(1.0)

    row = detect_divergence(
        index_return_20d=got.iloc[2]["index_return_20d"],
        breadth_change_5d=got.iloc[2]["breadth_change_5d"],
        index_return_percentile=got.iloc[2]["index_return_20d_percentile"],
        breadth_change_percentile=got.iloc[2]["breadth_change_percentile"],
    )
    assert row.strength == pytest.approx(0.5)


def test_index_features_compose_directly_with_divergence_metrics() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a"] * 23,
            "date": pd.date_range("2026-01-01", periods=23),
            "close": [100.0 + index for index in range(23)],
            "breadth_change_5d": [np.nan] * 5 + [0.01] * 18,
        }
    )
    index_features = add_index_features(frame)
    assert "index_return_20d" in index_features
    got = add_divergence_metrics(index_features, percentile_window=2)
    assert pd.isna(got.iloc[0]["index_return_20d"])
    assert pd.isna(got.iloc[0]["index_return_20d_percentile"])


def test_divergence_metrics_preserve_warmup_nans() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a"] * 3,
            "date": pd.date_range("2026-01-01", periods=3),
            "index_return_20d": [np.nan, np.nan, 0.1],
            "breadth_change_5d": [np.nan, 0.2, 0.3],
        }
    )
    got = add_divergence_metrics(frame, percentile_window=2)
    assert len(got) == 3
    assert got["index_return_20d"].isna().sum() == 2
    assert got["index_return_20d_percentile"].isna().all()
    assert got["breadth_change_percentile"].isna().all()


def test_divergence_percentiles_are_invariant_to_future_extension() -> None:
    prefix = pd.DataFrame(
        {
            "benchmark_index": ["a"] * 3,
            "date": pd.date_range("2026-01-01", periods=3),
            "index_return_20d": [0.1, 0.2, 0.3],
            "breadth_change_5d": [-0.3, -0.2, -0.1],
        }
    )
    future = pd.concat(
        [
            prefix,
            pd.DataFrame(
                {
                    "benchmark_index": ["a"],
                    "date": [pd.Timestamp("2026-01-04")],
                    "index_return_20d": [99.0],
                    "breadth_change_5d": [-99.0],
                }
            ),
        ],
        ignore_index=True,
    )
    got_prefix = add_divergence_metrics(prefix, percentile_window=2)
    got_future = add_divergence_metrics(future, percentile_window=2).iloc[:3]
    pd.testing.assert_frame_equal(got_prefix, got_future)


@pytest.mark.parametrize(
    "bad_frame",
    [
        pd.DataFrame({"benchmark_index": ["a"], "date": [None], "close": [1.0]}),
        pd.DataFrame({"benchmark_index": ["a", "a"], "date": ["2026-01-01"] * 2, "close": [1.0, 1.0]}),
        pd.DataFrame({"benchmark_index": ["a"], "date": ["not-a-date"], "close": [1.0]}),
        pd.DataFrame({"benchmark_index": ["a"], "date": ["2026-01-01"], "close": [np.inf]}),
    ],
)
def test_index_features_reject_bad_contracts(bad_frame: pd.DataFrame) -> None:
    with pytest.raises(DataContractError):
        add_index_features(bad_frame)


def test_index_features_are_deterministic_for_shuffled_rows() -> None:
    frame = pd.DataFrame(
        {
            "benchmark_index": ["a"] * 4,
            "date": pd.date_range("2026-01-01", periods=4),
            "close": [10.0, 11.0, 10.0, 12.0],
        }
    )
    expected = add_index_features(frame).reset_index(drop=True)
    got = add_index_features(frame.sample(frac=1.0, random_state=7)).reset_index(drop=True)
    pd.testing.assert_frame_equal(got, expected)
