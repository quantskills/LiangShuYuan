import pytest
from hypothesis import given
from hypothesis import strategies as st
from sector_group_pocket_pivot.scoring import interpolate_score


@given(st.floats(-10, 10, allow_nan=False, allow_infinity=False))
def test_interpolation_is_bounded(value: float) -> None:
    score = interpolate_score(value, ((0.0, 0.0), (1.0, 100.0)))
    assert 0.0 <= score <= 100.0


@pytest.mark.parametrize(
    "nodes",
    [
        ((0.0, 0.0), (1.0, 100.0)),
        ((0.0, 100.0), (1.0, 0.0)),
        ((0.0, 0.0), (1.0, 100.0), (2.0, 0.0)),
    ],
)
def test_interpolation_bounds_hold_for_monotonic_and_peaked_nodes(nodes) -> None:
    for value in (-100.0, -1.0, 0.0, 0.25, 0.75, 1.0, 1.5, 2.0, 100.0):
        assert 0.0 <= interpolate_score(value, nodes) <= 100.0
