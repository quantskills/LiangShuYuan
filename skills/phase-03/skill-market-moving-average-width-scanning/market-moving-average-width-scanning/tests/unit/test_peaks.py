import pandas as pd
import pytest

from market_breadth.errors import DataContractError
from market_breadth.indicators.peaks import confirm_peaks


def test_peak_is_confirmed_only_after_observed_drop() -> None:
    values = pd.Series([0.60, 0.70, 0.82, 0.81, 0.76])
    got = confirm_peaks(values, lookback=5, min_drop=0.05)
    assert not bool(got.loc[2, "confirmed"])
    assert got.loc[4, "peak_index"] == 2
    assert bool(got.loc[4, "confirmed"])


def test_peaks_are_deterministic_for_shuffled_date_rows() -> None:
    dates = pd.date_range("2026-01-01", periods=5)
    values = pd.Series([0.60, 0.70, 0.82, 0.81, 0.76], index=dates)
    expected = confirm_peaks(values, lookback=5, min_drop=0.05)
    got = confirm_peaks(values.sample(frac=1.0, random_state=11), lookback=5, min_drop=0.05)
    pd.testing.assert_frame_equal(got, expected)


def test_peak_confirmation_is_invariant_to_future_extension() -> None:
    dates = pd.date_range("2026-01-01", periods=7)
    values = pd.Series([0.60, 0.70, 0.82, 0.81, 0.76, 0.90, 0.40], index=dates)
    prefix = confirm_peaks(values.iloc[:5], lookback=5, min_drop=0.05)
    extended = confirm_peaks(values, lookback=5, min_drop=0.05).iloc[:5]
    pd.testing.assert_frame_equal(prefix, extended)


@pytest.mark.parametrize(
    "values",
    [
        pd.Series([0.5, None], index=pd.date_range("2026-01-01", periods=2)),
        pd.Series([0.5, float("inf")], index=pd.date_range("2026-01-01", periods=2)),
        pd.Series([0.5, 0.6], index=["2026-01-01", "not-a-date"]),
        pd.Series([0.5, 0.6], index=["2026-01-01", "2026-01-01"]),
    ],
)
def test_peaks_reject_bad_contracts(values: pd.Series) -> None:
    with pytest.raises(DataContractError):
        confirm_peaks(values, lookback=5, min_drop=0.05)
