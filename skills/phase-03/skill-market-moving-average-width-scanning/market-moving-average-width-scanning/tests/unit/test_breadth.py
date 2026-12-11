import pandas as pd
import pytest

from market_breadth.breadth.calculator import aggregate_breadth, compute_security_mas
from market_breadth.errors import DataContractError


def prices_for_two_symbols_with_equal_ma5() -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=5, freq="D").strftime("%Y-%m-%d")
    return pd.DataFrame(
        {
            "date": list(dates) * 2,
            "symbol": ["000001.SZ"] * 5 + ["000002.SZ"] * 5,
            "close": [1, 2, 3, 4, 2.5, 2, 2, 2, 2, 2],
        }
    )


def membership_with_one_short_history() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2026-01-05"] * 3,
            "universe": ["all_a"] * 3,
            "symbol": ["000001.SZ", "000002.SZ", "000003.SZ"],
            "included": [True] * 3,
        }
    )


def security_mas() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2026-01-05", "2026-01-05"],
            "symbol": ["000001.SZ", "000002.SZ"],
            "ma120": [10.0, 10.0],
            "above_ma120": [True, False],
        }
    )


def test_close_equal_to_ma_is_not_above() -> None:
    prices = prices_for_two_symbols_with_equal_ma5()
    got = compute_security_mas(prices, windows=(5,))
    row = got.query("symbol == '000001.SZ'").iloc[-1]
    assert not bool(row["above_ma5"])


def test_breadth_uses_calculable_count_not_eligible_count() -> None:
    got = aggregate_breadth(membership_with_one_short_history(), security_mas(), (120,))
    row = got.iloc[0]
    assert row["eligible_count"] == 3
    assert row["calculable_count"] == 2
    assert row["above_ma_count"] == 1
    assert row["breadth"] == 0.5
    assert row["coverage"] == 2 / 3


def test_breadth_allows_membership_in_multiple_universes() -> None:
    membership = pd.DataFrame(
        {
            "date": ["2026-01-05", "2026-01-05"],
            "universe": ["all_a", "large_cap"],
            "symbol": ["000001.SZ", "000001.SZ"],
            "included": [True, True],
        }
    )

    got = aggregate_breadth(membership, security_mas().iloc[[0]], (120,))

    assert got["universe"].tolist() == ["all_a", "large_cap"]
    assert got["eligible_count"].tolist() == [1, 1]
    assert got["calculable_count"].tolist() == [1, 1]
    assert got["above_ma_count"].tolist() == [1, 1]


def test_breadth_marks_missing_calculable_members() -> None:
    membership = membership_with_one_short_history().iloc[[2]].copy()
    got = aggregate_breadth(membership, security_mas(), (120,))
    row = got.iloc[0]
    assert pd.isna(row["breadth"])
    assert row["quality_flag"] == "no_calculable_members"


def test_security_mas_rejects_duplicate_keys() -> None:
    prices = prices_for_two_symbols_with_equal_ma5()
    prices = pd.concat([prices, prices.iloc[[0]]], ignore_index=True)
    with pytest.raises(DataContractError, match="duplicate price keys"):
        compute_security_mas(prices, windows=(5,))


def test_security_mas_rejects_non_positive_closes() -> None:
    prices = prices_for_two_symbols_with_equal_ma5()
    prices.loc[0, "close"] = 0
    with pytest.raises(DataContractError, match="close must be positive"):
        compute_security_mas(prices, windows=(5,))


@pytest.mark.parametrize("column", ["date", "symbol"])
def test_security_mas_rejects_null_keys(column: str) -> None:
    prices = prices_for_two_symbols_with_equal_ma5()
    prices.loc[0, column] = None

    with pytest.raises(DataContractError, match="null price keys"):
        compute_security_mas(prices, windows=(5,))


@pytest.mark.parametrize("close", [True, False, "not-a-number"])
def test_security_mas_rejects_boolean_or_nonnumeric_closes(close: object) -> None:
    prices = prices_for_two_symbols_with_equal_ma5()
    prices["close"] = prices["close"].astype(object)
    prices.loc[0, "close"] = close

    with pytest.raises(DataContractError, match="close must be numeric"):
        compute_security_mas(prices, windows=(5,))


@pytest.mark.parametrize("column", ["date", "universe", "symbol"])
def test_breadth_rejects_null_membership_keys(column: str) -> None:
    membership = membership_with_one_short_history()
    membership.loc[0, column] = None

    with pytest.raises(DataContractError, match="null membership keys"):
        aggregate_breadth(membership, security_mas(), (120,))


@pytest.mark.parametrize("included", [None, pd.NA, 1, "True"])
def test_breadth_requires_non_null_boolean_included_flags(included: object) -> None:
    membership = membership_with_one_short_history()
    membership["included"] = membership["included"].astype(object)
    membership.loc[0, "included"] = included

    with pytest.raises(DataContractError, match="included must be non-null booleans"):
        aggregate_breadth(membership, security_mas(), (120,))


def test_breadth_rejects_null_security_ma_keys() -> None:
    mas = security_mas()
    mas.loc[0, "date"] = None

    with pytest.raises(DataContractError, match="null security MA keys"):
        aggregate_breadth(membership_with_one_short_history(), mas, (120,))


def test_breadth_is_deterministic_for_shuffled_inputs() -> None:
    membership = membership_with_one_short_history()
    membership = membership.iloc[[2, 0, 1]].reset_index(drop=True)
    mas = security_mas().iloc[[1, 0]].reset_index(drop=True)

    expected = aggregate_breadth(
        membership_with_one_short_history(), security_mas(), (120,)
    )
    got = aggregate_breadth(membership, mas, (120,))

    pd.testing.assert_frame_equal(got, expected)


def test_breadth_invariants_hold() -> None:
    membership = membership_with_one_short_history()
    mas = security_mas()
    got = aggregate_breadth(membership, mas, (120,))
    assert (got["above_ma_count"] <= got["calculable_count"]).all()
    assert (got["calculable_count"] <= got["eligible_count"]).all()
    assert got["breadth"].dropna().between(0, 1).all()
    assert got["coverage"].between(0, 1).all()
