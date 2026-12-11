import pandas as pd

from market_breadth.indicators.arrangement import classify_arrangement


def arrangement_row(**overrides: float) -> dict[str, float]:
    row = {
        **{f"ma{window}_breadth": 0.5 for window in (5, 20, 60, 120)},
        **{f"ma{window}_change_5d": 0.0 for window in (5, 20, 60, 120)},
    }
    row.update(overrides)
    return row


def test_classifies_synchronous_expansion() -> None:
    row = arrangement_row(**{f"ma{window}_change_5d": 0.02 for window in (5, 20, 60, 120)})
    assert classify_arrangement(row, tolerance=0.01) == "synchronous_expansion"


def test_classifies_short_repair_as_unconfirmed() -> None:
    row = arrangement_row(ma5_change_5d=0.02, ma20_change_5d=0.005)
    assert classify_arrangement(row, tolerance=0.01) == "short_repair_unconfirmed"


def test_missing_long_period_is_conflict() -> None:
    row = arrangement_row(ma60_breadth=pd.NA)
    assert classify_arrangement(row, tolerance=0.01) == "conflict"


def test_directional_change_within_tolerance_is_not_directional() -> None:
    row = arrangement_row(
        ma5_breadth=0.7,
        ma20_breadth=0.5,
        ma5_change_5d=0.005,
    )
    assert classify_arrangement(row, tolerance=0.01) == "conflict"
