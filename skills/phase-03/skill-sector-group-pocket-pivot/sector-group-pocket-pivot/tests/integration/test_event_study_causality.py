import pandas as pd
from sector_group_pocket_pivot.event_study import EventStudyContext, evaluate_event


def _prices(include_future: bool) -> pd.DataFrame:
    rows = [
        {"date": "2026-01-01", "symbol": "A", "adjusted_close": 100.0},
        {"date": "2026-01-01", "symbol": "B", "adjusted_close": 100.0},
        {"date": "2026-01-02", "symbol": "A", "adjusted_close": 101.0},
        {"date": "2026-01-02", "symbol": "B", "adjusted_close": 102.0},
    ]
    if include_future:
        rows.extend(
            [
                {"date": date, "symbol": symbol, "adjusted_close": price}
                for date, prices in (
                    ("2026-01-05", (102.0, 103.0)),
                    ("2026-01-06", (103.0, 102.0)),
                    ("2026-01-07", (104.0, 103.0)),
                    ("2026-01-08", (105.0, 104.0)),
                )
                for symbol, price in zip(("A", "B"), prices)
            ]
        )
    return pd.DataFrame(rows)


def test_forward_prices_change_event_metrics_not_event_cohort() -> None:
    context = EventStudyContext("2026-01-01", ("A", "B"), _prices(False))
    before = evaluate_event(context, horizons=(1, 5))
    after = evaluate_event(
        EventStudyContext(context.event_date, context.event_members, _prices(True)), horizons=(1, 5)
    )

    assert before.event_members == after.event_members == ("A", "B")
    assert before.sample_size[1] == after.sample_size[1] == 2
    assert before.sample_size[5] == 0
    assert after.sample_size[5] == 2
