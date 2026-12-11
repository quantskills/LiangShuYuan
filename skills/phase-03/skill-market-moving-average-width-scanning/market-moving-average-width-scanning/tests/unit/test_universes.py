import pandas as pd
import pytest

from market_breadth.errors import DataContractError
from market_breadth.universes.builder import (
    build_all_a_membership,
    expand_index_membership,
    expand_index_memberships,
)


def trade_list_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2026-08-11"] * 4,
            "symbol": ["000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ"],
        }
    )


def daily_status_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2026-08-11"] * 4,
            "symbol": ["000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ"],
            "trade_status": [1, 0, 1, 1],
            "name": ["平安银行", "万科A", "ST风险股", "新股"],
        }
    )


def stock_detail_fixture(delist_date: str | None = None) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ"],
            "name": ["平安银行", "万科A", "ST风险股", "新股"],
            "list_date": ["2020-01-01", "2020-01-01", "2020-01-01", "2026-08-01"],
            "delist_date": [delist_date, None, None, None],
            "status": [0, 1, 1, 1],
        }
    )


def calendar_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.date_range("2020-01-01", "2026-08-11", freq="B").strftime("%Y-%m-%d")
        }
    )


def weights_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2026-06-30", "2026-07-02"],
            "symbol": ["000001.SZ", "000002.SZ"],
            "weight": [1.0, 1.0],
        }
    )


def test_all_a_excludes_st_suspension_and_young_listing() -> None:
    got = build_all_a_membership(
        date="2026-08-11",
        trade_list=trade_list_fixture(),
        daily=daily_status_fixture(),
        details=stock_detail_fixture(),
        trading_days=calendar_fixture(),
        min_listing_days=60,
    )
    assert set(got.loc[got["included"], "symbol"]) == {"000001.SZ"}
    assert set(got.loc[~got["included"], "exclusion_reason"]) == {
        "risk_warning", "suspended", "listing_age"
    }


def test_index_membership_never_uses_future_snapshot() -> None:
    got = expand_index_membership(weights_fixture(), ["2026-06-30", "2026-07-01"])
    assert got.query("date == '2026-06-30'")["snapshot_date"].max() <= "2026-06-30"
    assert got.query("date == '2026-07-01'")["snapshot_date"].max() == "2026-06-30"


@pytest.mark.parametrize(
    ("field", "value"),
    [("list_date", "bad-date"), ("delist_date", "bad-date")],
)
def test_all_a_rejects_invalid_non_null_detail_dates(field: str, value: str) -> None:
    details = stock_detail_fixture()
    details.loc[0, field] = value

    with pytest.raises(DataContractError, match=f"details {field} must contain valid dates"):
        build_all_a_membership(
            "2026-08-11", trade_list_fixture(), daily_status_fixture(),
            details, calendar_fixture(), 60,
        )


@pytest.mark.parametrize("field", ["trade_list", "daily"])
def test_all_a_rejects_invalid_non_null_date_values(field: str) -> None:
    frames = {"trade_list": trade_list_fixture(), "daily": daily_status_fixture()}
    frames[field].loc[0, "date"] = "bad-date"

    with pytest.raises(DataContractError, match=f"{field} date must contain valid dates"):
        build_all_a_membership(
            "2026-08-11", frames["trade_list"], frames["daily"],
            stock_detail_fixture(), calendar_fixture(), 60,
        )


@pytest.mark.parametrize("bad_date", ["bad-date", None])
def test_index_membership_rejects_invalid_weight_dates(bad_date: object) -> None:
    weights = weights_fixture()
    weights.loc[0, "date"] = bad_date

    with pytest.raises(DataContractError, match="weights date must contain valid dates"):
        expand_index_membership(weights, ["2026-07-01"])


@pytest.mark.parametrize("bad_date", ["bad-date", 20260701])
def test_index_membership_rejects_invalid_requested_dates(bad_date: object) -> None:
    with pytest.raises(DataContractError, match="requested date must contain valid dates"):
        expand_index_membership(weights_fixture(), [bad_date])


@pytest.mark.parametrize("bad_date", [20260701, 20260701.0])
def test_index_membership_rejects_numeric_dates(bad_date: object) -> None:
    weights = weights_fixture()
    weights.loc[0, "date"] = bad_date

    with pytest.raises(DataContractError, match="weights date must contain valid dates"):
        expand_index_membership(weights, ["2026-07-01"])


@pytest.mark.parametrize("bad_date", ["2026-07-01T00:00:00+08:00", "2026-07-01T00:00:00Z"])
def test_index_membership_rejects_timezone_aware_dates(bad_date: str) -> None:
    weights = weights_fixture()
    weights.loc[0, "date"] = bad_date

    with pytest.raises(DataContractError, match="weights date must contain valid dates"):
        expand_index_membership(weights, ["2026-07-01"])


def test_index_membership_rejects_mixed_timezone_dates() -> None:
    weights = weights_fixture()
    weights.loc[0, "date"] = "2026-07-01T00:00:00+08:00"

    with pytest.raises(DataContractError, match="weights date must contain valid dates"):
        expand_index_membership(weights, ["2026-07-01"])


def test_index_membership_is_sorted_by_contract_keys() -> None:
    weights = pd.DataFrame(
        {
            "date": ["2026-07-02", "2026-06-30", "2026-07-02"],
            "symbol": ["000002.SZ", "000003.SZ", "000001.SZ"],
            "weight": [1.0, 1.0, 1.0],
        }
    )

    got = expand_index_membership(weights, ["2026-07-03", "2026-07-01"])

    assert list(zip(got["date"], got["symbol"])) == [
        ("2026-07-01", "000003.SZ"),
        ("2026-07-03", "000001.SZ"),
        ("2026-07-03", "000002.SZ"),
    ]


def test_index_memberships_reject_duplicate_primary_keys_independent_of_input_order() -> None:
    duplicate = pd.DataFrame(
        {
            "date": ["2026-07-02", "2026-07-02"],
            "symbol": ["000002.SZ", "000002.SZ"],
            "weight": [0.25, 0.75],
        }
    )
    weights = {
        universe: weights_fixture()
        for universe in ("hs300", "zz500", "chinext", "star50")
    }
    messages = []
    for order in ([0, 1], [1, 0]):
        permuted = {**weights, "hs300": duplicate.iloc[order].reset_index(drop=True)}
        with pytest.raises(DataContractError, match="duplicate index membership primary keys") as exc:
            expand_index_memberships(permuted, ["2026-07-03"])
        messages.append(str(exc.value))

    assert messages == [messages[0], messages[0]]


def test_index_memberships_require_exact_four_universe_keys() -> None:
    weights = {universe: weights_fixture() for universe in ("hs300", "zz500", "chinext", "star50")}

    with pytest.raises(DataContractError, match="exactly hs300/zz500/chinext/star50"):
        expand_index_memberships({**weights, "other": weights_fixture()}, ["2026-07-01"])


def test_index_memberships_reject_requested_date_without_historical_snapshot() -> None:
    weights = {universe: weights_fixture() for universe in ("hs300", "zz500", "chinext", "star50")}

    with pytest.raises(DataContractError, match="missing_historical_snapshot:2026-01-01"):
        expand_index_memberships(weights, ["2026-01-01"])


def test_index_memberships_keep_four_universes_distinct_and_auditable() -> None:
    weights = {
        universe: pd.DataFrame(
            {
                "date": ["2026-06-30", "2026-07-02"],
                "symbol": [f"{symbol}.SZ", f"{symbol}9.SZ"],
                "weight": [1.0, 1.0],
            }
        )
        for universe, symbol in {
            "hs300": "000001",
            "zz500": "000002",
            "chinext": "000003",
            "star50": "000004",
        }.items()
    }

    got = expand_index_memberships(weights, ["2026-07-01", "2026-07-03"])

    assert set(got["universe"]) == set(weights)
    for universe, symbol in {
        "hs300": "000001",
        "zz500": "000002",
        "chinext": "000003",
        "star50": "000004",
    }.items():
        assert set(got.loc[got["universe"].eq(universe), "symbol"]) == {
            f"{symbol}.SZ", f"{symbol}9.SZ"
        }
    assert set(got["snapshot_date"]) == {"2026-06-30", "2026-07-02"}
    assert (got["snapshot_date"] <= got["date"]).all()
    assert set(got["audit_quality"]) == {"historical_snapshot"}
    assert {"date", "universe", "symbol", "snapshot_date", "audit_quality"}.issubset(got.columns)


@pytest.mark.parametrize("frame_name", ["trade_list", "daily"])
def test_all_a_requires_valid_date_columns(frame_name: str) -> None:
    frames = {
        "trade_list": trade_list_fixture(),
        "daily": daily_status_fixture(),
    }
    frames[frame_name] = frames[frame_name].drop(columns="date")

    with pytest.raises(DataContractError, match=f"{frame_name} missing required columns"):
        build_all_a_membership(
            "2026-08-11", frames["trade_list"], frames["daily"],
            stock_detail_fixture(), calendar_fixture(), 60,
        )


def test_all_a_rejects_invalid_date_values_in_date_specific_inputs() -> None:
    trade_list = trade_list_fixture()
    trade_list.loc[0, "date"] = "not-a-date"

    with pytest.raises(DataContractError, match="trade_list date must contain valid dates"):
        build_all_a_membership(
            "2026-08-11", trade_list, daily_status_fixture(),
            stock_detail_fixture(), calendar_fixture(), 60,
        )


def test_stock_delisted_after_analysis_date_remains_historically_eligible() -> None:
    details = stock_detail_fixture(delist_date="2026-12-31")
    got = build_all_a_membership(
        "2026-08-11", trade_list_fixture(), daily_status_fixture(),
        details, calendar_fixture(), 60,
    )
    assert bool(got.query("symbol == '000001.SZ'").iloc[0]["included"])
