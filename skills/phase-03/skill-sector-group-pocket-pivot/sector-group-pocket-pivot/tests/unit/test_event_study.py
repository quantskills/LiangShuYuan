import pandas as pd
import pytest
from sector_group_pocket_pivot.event_study import EventStudyContext, evaluate_event


def test_event_study_keeps_event_date_cohort() -> None:
    prices = pd.DataFrame(
        [
            {"date": "2026-01-01", "symbol": s, "adjusted_close": p}
            for s, p in (("A", 100.0), ("B", 100.0), ("C", 100.0), ("D", 100.0))
        ]
        + [
            {"date": "2026-01-02", "symbol": s, "adjusted_close": p}
            for s, p in (("A", 101.0), ("B", 102.0), ("C", 99.0), ("D", 200.0))
        ]
        + [
            {"date": "2026-01-06", "symbol": s, "adjusted_close": p}
            for s, p in (("A", 105.0), ("B", 104.0), ("C", 101.0), ("D", 300.0))
        ]
        + [
            {"date": date, "symbol": s, "adjusted_close": p}
            for date, prices_for_date in (
                ("2026-01-07", (106.0, 105.0, 102.0, 301.0)),
                ("2026-01-08", (107.0, 106.0, 103.0, 302.0)),
                ("2026-01-09", (108.0, 107.0, 104.0, 303.0)),
            )
            for s, p in zip(("A", "B", "C", "D"), prices_for_date)
        ]
    )
    result = evaluate_event(
        EventStudyContext(
            event_date="2026-01-01",
            event_members=("A", "B", "C"),
            prices=prices,
        ),
        horizons=(1, 5, 10, 20),
    )
    assert result.event_members == ("A", "B", "C")
    assert set(result.horizons) == {1, 5, 10, 20}
    assert result.sample_size[1] == 3
    assert result.coverage[5] == 1.0


def test_missing_endpoint_is_not_forward_filled() -> None:
    prices = pd.DataFrame(
        [
            {"date": "2026-01-01", "symbol": "A", "adjusted_close": 100.0},
            {"date": "2026-01-02", "symbol": "A", "adjusted_close": 101.0},
        ]
    )
    result = evaluate_event(EventStudyContext("2026-01-01", ("A",), prices), horizons=(1, 5))
    assert result.sample_size[1] == 1
    assert result.sample_size[5] == 0
    assert result.industry_return[5] is None


def test_horizon_uses_observed_trading_day_endpoint_not_calendar_offset() -> None:
    prices = pd.DataFrame(
        [
            {"date": date, "symbol": "A", "adjusted_close": price}
            for date, price in (
                ("2026-01-09", 100.0),  # Friday
                ("2026-01-12", 101.0),  # Monday: first trading day after event
                ("2026-01-13", 102.0),
            )
        ]
    )

    result = evaluate_event(EventStudyContext("2026-01-09", ("A",), prices), horizons=(1,))

    assert result.industry_return[1] == pytest.approx(0.01)


def test_missing_all_a_benchmark_is_unavailable() -> None:
    prices = pd.DataFrame(
        [
            {"date": "2026-01-01", "symbol": "A", "adjusted_close": 100.0},
            {"date": "2026-01-02", "symbol": "A", "adjusted_close": 110.0},
        ]
    )

    result = evaluate_event(EventStudyContext("2026-01-01", ("A",), prices), horizons=(1,))

    assert result.industry_return[1] == pytest.approx(0.10)
    assert result.all_a_return[1] is None
    assert result.excess_return[1] is None
