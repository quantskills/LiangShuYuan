import pandas as pd
import sys
from hypothesis import Phase, example, given, settings as hypothesis_settings, strategies as st

from market_breadth.breadth.calculator import aggregate_breadth


# Hypothesis' DataTree backend requires dataclass-slots support unavailable on
# Python 3.10. Keep boundary examples there; newer supported runtimes retain
# generated and shrinking coverage.
_HYPOTHESIS_PHASES = (Phase.explicit,) if sys.version_info < (3, 11) else tuple(Phase)


def _breadth_inputs(eligible: int, calculable: int, above: int):
    symbols = [f"S{index}" for index in range(eligible)]
    membership = pd.DataFrame({
        "date": ["2026-08-11"] * eligible,
        "universe": ["all_a"] * eligible,
        "symbol": symbols,
        "included": [True] * eligible,
    })
    security_mas = pd.DataFrame({
        "date": ["2026-08-11"] * eligible,
        "symbol": symbols,
        "ma20": [1.0] * calculable + [pd.NA] * (eligible - calculable),
        "above_ma20": [True] * above + [False] * (calculable - above) + [pd.NA] * (eligible - calculable),
    })
    return membership, security_mas


@example(inputs=_breadth_inputs(1, 0, 0))
@example(inputs=_breadth_inputs(3, 2, 1))
@example(inputs=_breadth_inputs(5000, 5000, 5000))
@given(inputs=st.tuples(st.integers(1, 5000), st.integers(0, 5000), st.integers(0, 5000)).map(
    lambda values: _breadth_inputs(values[0], min(values[1], values[0]), min(values[2], values[1], values[0]))
))
@hypothesis_settings(max_examples=50, deadline=None, database=None, phases=_HYPOTHESIS_PHASES)
def test_production_breadth_calculator_preserves_count_invariants(inputs) -> None:
    membership, security_mas = inputs
    result = aggregate_breadth(membership, security_mas, (20,))
    row = result.iloc[0]
    assert 0 <= row["above_ma_count"] <= row["calculable_count"] <= row["eligible_count"]
    assert row["breadth"] is pd.NA or 0 <= row["breadth"] <= 1
    assert 0 <= row["coverage"] <= 1


@example(1)
@example(5000)
@given(eligible=st.integers(min_value=1, max_value=5000))
@hypothesis_settings(max_examples=50, deadline=None, database=None, phases=_HYPOTHESIS_PHASES)
def test_production_breadth_calculator_marks_zero_calculable_as_null(eligible: int) -> None:
    symbols = [f"S{index}" for index in range(eligible)]
    membership = pd.DataFrame({
        "date": ["2026-08-11"] * eligible,
        "universe": ["all_a"] * eligible,
        "symbol": symbols,
        "included": [True] * eligible,
    })
    security_mas = pd.DataFrame({
        "date": ["2026-08-11"] * eligible,
        "symbol": symbols,
        "ma20": [pd.NA] * eligible,
        "above_ma20": [pd.NA] * eligible,
    })

    result = aggregate_breadth(membership, security_mas, (20,))
    row = result.iloc[0]
    assert row["calculable_count"] == 0
    assert pd.isna(row["breadth"])
    assert row["coverage"] == 0
