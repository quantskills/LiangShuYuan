import pandas as pd
from pandas.testing import assert_frame_equal
from sector_group_pocket_pivot.indicators import add_indicators


def make_panel(rows_per_symbol: int = 80) -> pd.DataFrame:
    records: list[dict[str, object]] = []
    for symbol, offset in (("A", 0.0), ("B", 100.0)):
        for day in range(rows_per_symbol):
            close = 20.0 + offset + day * 0.1
            records.append(
                {
                    "symbol": symbol,
                    "date": pd.Timestamp("2026-01-01") + pd.Timedelta(days=day),
                    "adjusted_open": close - 0.4,
                    "adjusted_high": close + 0.8,
                    "adjusted_low": close - 0.8,
                    "adjusted_close": close,
                    "raw_volume": 1_000.0 + day * 10.0 + offset,
                    "raw_amount": 1_000_000.0 + day * 100.0 + offset,
                }
            )
    return pd.DataFrame(records)


def test_future_rows_do_not_change_past_indicators() -> None:
    full = make_panel()

    past = add_indicators(full.iloc[:120].copy(), atr_window=20)
    replay = add_indicators(full.copy(), atr_window=20).iloc[:120]

    assert_frame_equal(past.reset_index(drop=True), replay.reset_index(drop=True))


def test_indicators_reset_at_symbol_boundary() -> None:
    result = add_indicators(make_panel(3), atr_window=2)
    second_symbol = result[result["symbol"] == "B"].reset_index(drop=True)

    assert pd.isna(second_symbol.loc[0, "adjusted_return"])
    assert pd.isna(second_symbol.loc[0, "true_range"])
    assert pd.isna(second_symbol.loc[0, "prior_volume_ma20"])
