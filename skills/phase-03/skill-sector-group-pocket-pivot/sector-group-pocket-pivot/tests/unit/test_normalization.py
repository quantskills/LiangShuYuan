from pathlib import Path

import pandas as pd
import pytest
from pandas.api.types import is_float_dtype
from sector_group_pocket_pivot.errors import DataContractError
from sector_group_pocket_pivot.normalization import align_bars, normalize_daily

FIXTURES = Path("sector-group-pocket-pivot/tests/fixtures")


def test_fixture_bars_are_normalized_and_sorted() -> None:
    raw = normalize_daily(pd.read_csv(FIXTURES / "raw_bars.csv"), adjusted=False)

    assert str(raw["date"].dtype) == "datetime64[ns]"
    assert list(raw["symbol"]) == ["000001.SZ", "000001.SZ"]
    assert raw.loc[0, "date"] == pd.Timestamp("2026-08-12")
    assert raw.loc[0, "volume"] == 100.0
    assert all(
        is_float_dtype(raw[column])
        for column in (
            "open",
            "high",
            "low",
            "close",
            "pre_close",
            "volume",
            "amount",
            "trade_status",
            "limit_up",
            "limit_down",
        )
    )


def test_align_bars_keeps_adjusted_prices_and_raw_liquidity() -> None:
    raw = normalize_daily(pd.read_csv(FIXTURES / "raw_bars.csv"), adjusted=False)
    adjusted = normalize_daily(pd.read_csv(FIXTURES / "adjusted_bars.csv"), adjusted=True)

    panel = align_bars(raw, adjusted)

    assert panel.loc[0, "adjusted_close"] == 5.4
    assert panel.loc[0, "raw_volume"] == 100.0
    assert panel.loc[0, "raw_amount"] == 1080.0
    assert panel.loc[0, "raw_limit_up"] == 11.0
    assert panel.loc[0, "raw_trade_status"] == 0
    assert panel.loc[0, "adjustment_factor_open"] == 2.0
    assert panel.loc[0, "adjustment_factor_high"] == 2.0
    assert panel.loc[0, "adjustment_factor_low"] == 2.0
    assert panel.loc[0, "adjustment_factor_close"] == 2.0
    assert all(
        panel[column].gt(0).all()
        for column in (
            "adjustment_factor_open",
            "adjustment_factor_high",
            "adjustment_factor_low",
            "adjustment_factor_close",
        )
    )
    assert all(
        is_float_dtype(panel[column])
        for column in (
            "adjusted_open",
            "adjusted_high",
            "adjusted_low",
            "adjusted_close",
            "raw_volume",
            "raw_amount",
            "raw_trade_status",
            "raw_limit_up",
            "raw_limit_down",
            "raw_pre_close",
            "adjustment_factor",
        )
    )
    assert "volume" not in panel.columns
    assert "amount" not in panel.columns


def test_duplicate_symbol_date_is_rejected() -> None:
    frame = pd.DataFrame(
        [{"date": "20260812", "symbol": "000001.SZ", "open": 1, "high": 1, "low": 1, "close": 1}]
        * 2
    )

    with pytest.raises(DataContractError, match="duplicate"):
        normalize_daily(frame, adjusted=True)


def test_invalid_rows_and_missing_columns_are_rejected() -> None:
    invalid = pd.DataFrame(
        [{"date": "2026-08-12", "symbol": "A", "open": 2, "high": 1, "low": 1, "close": 1}]
    )
    missing = invalid.drop(columns=["low"])

    with pytest.raises(DataContractError, match="high/low"):
        normalize_daily(invalid, adjusted=True)
    with pytest.raises(DataContractError, match="missing required columns.*low"):
        normalize_daily(missing, adjusted=True)


def test_corporate_action_factor_mismatch_is_rejected() -> None:
    raw = normalize_daily(pd.read_csv(FIXTURES / "raw_bars.csv").iloc[:1], adjusted=False)
    adjusted_frame = pd.read_csv(FIXTURES / "adjusted_bars.csv").iloc[:1].copy()
    adjusted_frame.loc[0, "high"] = 6.0
    adjusted = normalize_daily(adjusted_frame, adjusted=True)

    with pytest.raises(DataContractError, match="CORPORATE_ACTION_MISMATCH"):
        align_bars(raw, adjusted)


def test_alignment_requires_matching_one_to_one_keys() -> None:
    raw = normalize_daily(pd.read_csv(FIXTURES / "raw_bars.csv"), adjusted=False)
    adjusted = normalize_daily(pd.read_csv(FIXTURES / "adjusted_bars.csv").iloc[:1], adjusted=True)

    with pytest.raises(DataContractError, match="one-to-one"):
        align_bars(raw, adjusted)


def test_alignment_converts_duplicate_merge_error_to_data_contract_error() -> None:
    raw = normalize_daily(pd.read_csv(FIXTURES / "raw_bars.csv"), adjusted=False)
    raw = pd.concat([raw, raw.iloc[[0]]], ignore_index=True)
    adjusted = normalize_daily(pd.read_csv(FIXTURES / "adjusted_bars.csv"), adjusted=True)

    with pytest.raises(DataContractError, match="duplicate"):
        align_bars(raw, adjusted)


def test_raw_limit_fields_must_enclose_raw_prices() -> None:
    raw_frame = pd.read_csv(FIXTURES / "raw_bars.csv").iloc[:1].copy()
    raw_frame.loc[0, "limit_up"] = 10.5
    raw = normalize_daily(raw_frame, adjusted=False)
    adjusted = normalize_daily(pd.read_csv(FIXTURES / "adjusted_bars.csv").iloc[:1], adjusted=True)

    with pytest.raises(DataContractError, match="CORPORATE_ACTION_MISMATCH"):
        align_bars(raw, adjusted)
