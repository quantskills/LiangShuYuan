from __future__ import annotations

import pandas as pd

from factor import calculate_factor, normalize_bars


def _sample_bars() -> pd.DataFrame:
    dates = pd.date_range("2024-01-02", periods=90, freq="B")
    rows = []
    for offset, symbol in enumerate(["AG", "AU"]):
        for idx, date in enumerate(dates):
            close = 100.0 + offset * 8.0 + idx * 0.2
            rows.append(
                {
                    "date": date,
                    "symbol": symbol,
                    "open": close - 0.1,
                    "high": close + 0.5,
                    "low": close - 0.5,
                    "close": close,
                    "volume": 1000 + idx,
                    "open_interest": 5000 + idx * (2 if symbol == "AG" else -1),
                }
            )
    return pd.DataFrame(rows)


def test_daily_factor_schema_and_bounds() -> None:
    bars = normalize_bars(_sample_bars(), "daily")
    factor = calculate_factor(bars, "daily", [5])
    assert not factor.empty
    assert set(factor["symbol"]) == {"AG", "AU"}
    assert factor["factor_id"].eq("OIPD_daily_5").all()
    assert factor["score"].dropna().between(0.0, 100.0).all()
    assert factor["signal"].dropna().between(-1.0, 1.0).all()
    assert factor["confidence"].dropna().between(0.0, 1.0).all()


def main() -> int:
    test_daily_factor_schema_and_bounds()
    print("F4 synthetic tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
