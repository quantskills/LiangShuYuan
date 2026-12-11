import pandas as pd
import pytest
from sector_group_pocket_pivot.eligibility import (
    active_l2_memberships,
    eligible_symbols,
    eligible_symbols_on_date,
)
from sector_group_pocket_pivot.errors import DataContractError


def test_out_date_is_exclusive() -> None:
    members = pd.DataFrame(
        [{"stock_symbol": "A", "l2_code": "801001", "in_date": "20260101", "out_date": "20260601"}]
    )
    assert active_l2_memberships(members, pd.Timestamp("2026-05-31"))["stock_symbol"].tolist() == [
        "A"
    ]
    assert active_l2_memberships(members, pd.Timestamp("2026-06-01")).empty


def test_current_membership_does_not_backfill_history() -> None:
    members = pd.DataFrame(
        [{"stock_symbol": "A", "l2_code": "801001", "in_date": "20260701", "out_date": None}]
    )
    assert active_l2_memberships(members, pd.Timestamp("2026-06-30")).empty


def test_duplicate_active_memberships_are_rejected() -> None:
    members = pd.DataFrame(
        [
            {"stock_symbol": "A", "l2_code": "801001", "in_date": "20260101", "out_date": None},
            {"stock_symbol": "A", "l2_code": "801002", "in_date": "20260101", "out_date": None},
        ]
    )
    with pytest.raises(DataContractError, match="duplicate active"):
        active_l2_memberships(members, pd.Timestamp("2026-06-01"))


def test_missing_trade_list_date_is_a_data_contract_error() -> None:
    with pytest.raises(DataContractError, match="trade-list date"):
        eligible_symbols(
            pd.Timestamp("2026-04-30"),
            pd.DataFrame({"symbol": ["A"]}),
            pd.DataFrame(),
            pd.DataFrame(),
            pd.DataFrame(),
            pd.DataFrame({"nature_date": ["20260430"], "is_trade": [True]}),
        )


def test_missing_trade_list_date_value_is_a_data_contract_error() -> None:
    with pytest.raises(DataContractError, match="trade-list date"):
        eligible_symbols(
            pd.Timestamp("2026-04-30"),
            pd.DataFrame({"date": [None], "symbol": ["A"]}),
            pd.DataFrame(),
            pd.DataFrame(),
            pd.DataFrame(),
            pd.DataFrame({"nature_date": ["20260430"], "is_trade": [True]}),
        )


def test_eligibility_reconstructs_point_in_time_gates() -> None:
    analysis_date = pd.Timestamp("2026-04-30")
    dates = pd.date_range("2026-01-01", analysis_date, freq="B")
    trade_list = pd.DataFrame({"date": [analysis_date] * 6, "symbol": list("ABCDEF")})
    details = pd.DataFrame(
        [
            {
                "symbol": "A",
                "listed_date": "20250101",
                "de_listed_date": None,
                "special_type": "N",
                "status": "正常",
            },
            {
                "symbol": "B",
                "listed_date": "20260301",
                "de_listed_date": None,
                "special_type": "N",
                "status": "正常",
            },
            {
                "symbol": "C",
                "listed_date": "20250101",
                "de_listed_date": "20260430",
                "special_type": "N",
                "status": "正常",
            },
            {
                "symbol": "D",
                "listed_date": "20250101",
                "de_listed_date": None,
                "special_type": "N",
                "status": "正常",
            },
            {
                "symbol": "E",
                "listed_date": "20250101",
                "de_listed_date": None,
                "special_type": "N",
                "status": "正常",
            },
            {
                "symbol": "F",
                "listed_date": "20250101",
                "de_listed_date": None,
                "special_type": "N",
                "status": "正常",
            },
        ]
    )
    changes = pd.DataFrame(
        [
            {"symbol": "E", "change_date": "20260401", "type": "ADD", "description": "ST"},
        ]
    )
    panel = pd.concat(
        [
            pd.DataFrame(
                {
                    "symbol": ["A"] * len(dates),
                    "date": dates,
                    "raw_volume": 100,
                    "raw_amount": 1e8,
                    "raw_trade_status": 0,
                    "raw_high": 11,
                    "raw_low": 9,
                    "adjusted_close": 10,
                }
            ),
            pd.DataFrame(
                {
                    "symbol": ["D"] * len(dates),
                    "date": dates,
                    "raw_volume": 100,
                    "raw_amount": 1e8,
                    "raw_trade_status": 1,
                    "raw_high": 11,
                    "raw_low": 9,
                    "adjusted_close": 10,
                }
            ),
            pd.DataFrame(
                {
                    "symbol": ["E"] * len(dates),
                    "date": dates,
                    "raw_volume": 100,
                    "raw_amount": 1e8,
                    "raw_trade_status": 0,
                    "raw_high": 11,
                    "raw_low": 9,
                    "adjusted_close": 10,
                }
            ),
            pd.DataFrame(
                {
                    "symbol": ["F"] * len(dates),
                    "date": dates,
                    "raw_volume": 100,
                    "raw_amount": 1e8,
                    "raw_trade_status": 0,
                    "raw_high": 11,
                    "raw_low": 9,
                    "adjusted_close": 10,
                }
            ),
        ],
        ignore_index=True,
    )
    one_price = panel["symbol"].eq("F") & panel["date"].eq(analysis_date)
    panel.loc[one_price, "raw_high"] = 10
    panel.loc[one_price, "raw_low"] = 10
    eligible, rejected = eligible_symbols(analysis_date, trade_list, details, changes, panel, dates)
    assert eligible == ["A"]
    assert dict(zip(rejected["symbol"], rejected["reason_code"])) == {
        "B": "INSUFFICIENT_LISTING_HISTORY",
        "C": "DELISTED",
        "D": "SUSPENDED",
        "E": "RISK_WARNING",
        "F": "ONE_PRICE_BAR",
    }


def _simple_eligibility_inputs(
    *,
    analysis_date: str = "2026-01-02",
    listed_date: str = "2026-01-01",
    panel_dates: tuple[str, ...] = ("2026-01-01", "2026-01-02"),
    changes: pd.DataFrame | None = None,
) -> tuple[pd.Timestamp, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DatetimeIndex]:
    point = pd.Timestamp(analysis_date)
    dates = pd.DatetimeIndex(pd.to_datetime(panel_dates))
    trade_list = pd.DataFrame({"date": [point], "symbol": ["A"]})
    details = pd.DataFrame(
        [
            {
                "symbol": "A",
                "listed_date": listed_date,
                "de_listed_date": None,
                "special_type": "N",
                "status": "正常",
            }
        ]
    )
    panel = pd.DataFrame(
        {
            "symbol": "A",
            "date": dates,
            "raw_volume": 100,
            "raw_amount": 100,
            "raw_trade_status": 0,
            "raw_high": 11,
            "raw_low": 9,
            "adjusted_close": 10,
        }
    )
    return (
        point,
        trade_list,
        details,
        changes if changes is not None else pd.DataFrame(),
        panel,
        dates,
    )


def test_st_removal_restores_eligibility() -> None:
    inputs = _simple_eligibility_inputs(
        changes=pd.DataFrame(
            [
                {"symbol": "A", "change_date": "2025-12-01", "type": "ADD", "description": "ST"},
                {
                    "symbol": "A",
                    "change_date": "2026-01-01",
                    "type": "REMOVE",
                    "description": "解除ST",
                },
            ]
        )
    )
    eligible, rejected = eligible_symbols(*inputs, min_listing_days=2)
    assert eligible == ["A"]
    assert rejected.empty


def test_future_status_and_panel_rows_do_not_change_historical_eligibility() -> None:
    inputs = _simple_eligibility_inputs(
        changes=pd.DataFrame(
            [
                {"symbol": "A", "change_date": "2026-01-03", "type": "ADD", "description": "ST"},
            ]
        )
    )
    point, trade_list, details, changes, panel, calendar = inputs
    panel = pd.concat(
        [
            panel,
            pd.DataFrame(
                [
                    {
                        "symbol": "A",
                        "date": "2026-01-03",
                        "raw_volume": 0,
                        "raw_amount": 0,
                        "raw_trade_status": 1,
                        "raw_high": 10,
                        "raw_low": 10,
                        "adjusted_close": 10,
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    eligible, rejected = eligible_symbols(
        point,
        trade_list,
        details,
        changes,
        panel,
        calendar,
        min_listing_days=2,
    )
    assert eligible == ["A"]
    assert rejected.empty


def test_same_day_status_changes_are_input_order_invariant() -> None:
    changes = pd.DataFrame(
        [
            {"symbol": "A", "change_date": "2026-01-02", "type": "REMOVE", "description": "解除ST"},
            {"symbol": "A", "change_date": "2026-01-02", "type": "ADD", "description": "ST"},
        ]
    )
    inputs = _simple_eligibility_inputs(changes=changes)
    result_a = eligible_symbols(*inputs, min_listing_days=2)
    result_b = eligible_symbols(
        *inputs[:3], changes.iloc[::-1].reset_index(drop=True), *inputs[4:], min_listing_days=2
    )
    assert result_a[0] == result_b[0]
    pd.testing.assert_frame_equal(result_a[1], result_b[1])


def test_price_history_excludes_bars_before_listing_date() -> None:
    inputs = _simple_eligibility_inputs(
        analysis_date="2026-01-03",
        listed_date="2026-01-02",
        panel_dates=("2026-01-01", "2026-01-03"),
    )
    point, trade_list, details, changes, panel, _ = inputs
    calendar = pd.DatetimeIndex(pd.to_datetime(["2026-01-02", "2026-01-03"]))
    eligible, rejected = eligible_symbols(
        point,
        trade_list,
        details,
        changes,
        panel,
        calendar,
        min_listing_days=2,
    )
    assert eligible == []
    assert rejected.to_dict("records") == [
        {"symbol": "A", "reason_code": "INSUFFICIENT_PRICE_HISTORY"}
    ]


def test_historical_eligibility_reuses_risk_gate() -> None:
    point, _, details, _, panel, calendar = _simple_eligibility_inputs(
        analysis_date="2026-01-03",
        panel_dates=("2026-01-01", "2026-01-02", "2026-01-03"),
    )
    changes = pd.DataFrame(
        [
            {"symbol": "A", "change_date": "2026-01-02", "type": "ADD", "description": "ST"},
            {"symbol": "A", "change_date": "2026-01-03", "type": "REMOVE", "description": "解除ST"},
        ]
    )
    assert (
        eligible_symbols_on_date(
            pd.Timestamp("2026-01-02"),
            ["A"],
            details,
            changes,
            panel,
            calendar,
            min_listing_days=2,
        )
        == set()
    )
    assert eligible_symbols_on_date(
        point,
        ["A"],
        details,
        changes,
        panel,
        calendar,
        min_listing_days=2,
    ) == {"A"}
