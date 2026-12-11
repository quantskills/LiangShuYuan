from __future__ import annotations

import pandas as pd

from factor import calculate_ensemble_from_components, normalize_f12_position_frame


def test_ensemble_weight_bounds() -> None:
    components = pd.DataFrame(
        {
            "symbol": ["AU", "RB", "I"],
            "trade_date": ["2026-01-02", "2026-01-02", "2026-01-02"],
            "dominant_cr5": [0.0, 0.5, 1.0],
            "control_quality": [0.0, 0.5, 1.0],
            "f13_v3_raw": [-1.0, 0.2, 1.0],
            "f13_inc_raw": [-1.0, 0.6, 1.0],
            "change_consistency": [0.0, 0.5, 1.0],
        }
    )
    factor = calculate_ensemble_from_components(
        components,
        symbols=["AU", "RB", "I"],
        start_date="2026-01-01",
        end_date="2026-01-03",
    )
    assert not factor.empty
    weight_sum = factor["inc_weight"] + factor["conc_weight"]
    assert weight_sum.round(12).eq(1.0).all()
    assert factor["inc_weight"].between(0.30, 0.85).all()
    assert factor["conc_weight"].between(0.15, 0.70).all()
    assert factor["signal"].between(-1.0, 1.0).all()
    assert factor["confidence"].between(0.0, 1.0).all()


def test_symbol_contract_collapse_deduplicates_brokers() -> None:
    raw = pd.DataFrame(
        {
            "symbol": ["AU2406", "AU2412", "AU2406", "AU2412"],
            "trade_date": ["2026-01-02"] * 4,
            "rank": [1, 2, 3, 4],
            "broker": ["中信期货", "中信期货", "海通期货", "海通期货"],
            "long_position": [100.0, 30.0, 60.0, 10.0],
            "long_change": [5.0, 1.0, 3.0, 1.0],
            "short_position": [20.0, 5.0, 30.0, 5.0],
            "short_change": [1.0, 0.0, 2.0, 0.0],
            "volume": [1000.0, 300.0, 600.0, 100.0],
        }
    )
    normalized = normalize_f12_position_frame(raw)
    assert set(normalized["symbol"]) == {"AU"}
    assert not normalized.duplicated(["symbol", "trade_date", "broker"]).any()
    citic = normalized.loc[normalized["broker"].eq("中信期货")].iloc[0]
    assert citic["long_position"] == 130.0
    assert citic["short_position"] == 25.0


def main() -> int:
    test_ensemble_weight_bounds()
    test_symbol_contract_collapse_deduplicates_brokers()
    print("F11 synthetic tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
