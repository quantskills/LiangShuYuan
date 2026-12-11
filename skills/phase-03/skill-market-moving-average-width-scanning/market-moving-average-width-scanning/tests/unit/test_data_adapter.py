import pandas as pd
import pytest
from panda_data.exceptions import ServiceError

from market_breadth.data_adapter.normalize import normalize_daily
from market_breadth.data_adapter import panda as panda_adapter
from market_breadth.data_adapter.panda import PandaDataGateway, credentials_from_env
from market_breadth.data_adapter.retry import _call_with_retry, date_chunks
from market_breadth.errors import DataContractError


def test_credentials_are_environment_only(monkeypatch) -> None:
    monkeypatch.delenv("PANDA_DATA_USERNAME", raising=False)
    monkeypatch.delenv("PANDA_DATA_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="PANDA_DATA_USERNAME"):
        credentials_from_env()


def test_daily_aliases_normalize_to_stable_schema() -> None:
    raw = pd.DataFrame(
        {
            "trade_date": ["20260811"],
            "stock_symbol": ["000001.SZ"],
            "close": [10.5],
            "trade_status": [1],
            "name": ["平安银行"],
        }
    )
    got = normalize_daily(raw)
    assert list(got.columns) == ["date", "symbol", "close", "trade_status", "name"]
    assert got.loc[0, "date"] == "2026-08-11"


def test_daily_close_preserves_nulls_but_rejects_nonnumeric_values() -> None:
    raw = pd.DataFrame(
        {
            "trade_date": ["20260811", "20260812"],
            "stock_symbol": ["000001.SZ", "000002.SZ"],
            "close": [None, "not-a-number"],
            "trade_status": [1, 1],
            "name": ["平安银行", "万科A"],
        }
    )
    with pytest.raises(DataContractError, match="close"):
        normalize_daily(raw)


def test_daily_close_nulls_remain_null() -> None:
    raw = pd.DataFrame(
        {
            "trade_date": ["20260811"],
            "stock_symbol": ["000001.SZ"],
            "close": [None],
            "trade_status": [1],
            "name": ["平安银行"],
        }
    )
    got = normalize_daily(raw)
    assert pd.isna(got.loc[0, "close"])


def test_request_chunks_stay_below_sdk_limit() -> None:
    chunks = date_chunks("20200101", "20260811", max_calendar_days=1460)
    assert chunks[0][0] == "20200101"
    assert chunks[-1][1] == "20260811"
    assert all(
        (pd.Timestamp(end) - pd.Timestamp(start)).days <= 1460
        for start, end in chunks
    )


def test_token_expiry_refreshes_and_retries(monkeypatch) -> None:
    calls = 0
    refreshes = []

    def operation(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ServiceError("token expired", code=200004)
        return "ok"

    assert _call_with_retry(operation, refresh_auth=lambda: refreshes.append(True)) == "ok"
    assert calls == 2
    assert refreshes == [True]


@pytest.mark.parametrize("code", [500001, 500010])
def test_rate_limit_codes_wait_a_full_window_before_retry(monkeypatch, code) -> None:
    calls = 0
    waits = []

    def operation(**kwargs):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise ServiceError("rate limited", code=code)
        return "ok"

    monkeypatch.setattr("market_breadth.data_adapter.retry.time.sleep", waits.append)
    monkeypatch.setenv("MB_RATE_LIMIT_WAIT", "60")
    # Per-minute rate limits only clear when the window rolls over, so each retry
    # waits a full window rather than the short exponential backoff used for
    # transient network errors.
    assert _call_with_retry(operation, base_wait=2.0) == "ok"
    assert calls == 3
    assert waits == [60.0, 60.0]


def test_network_errors_retry_with_wait_cap(monkeypatch) -> None:
    calls = 0
    waits = []

    def operation(**kwargs):
        nonlocal calls
        calls += 1
        if calls < 6:
            raise TimeoutError("offline")
        return "ok"

    monkeypatch.setattr("market_breadth.data_adapter.retry.time.sleep", waits.append)
    assert _call_with_retry(operation, base_wait=10.0) == "ok"
    assert calls == 6
    assert waits == [10.0, 20.0, 30.0, 30.0, 30.0]


@pytest.mark.parametrize("failure", [RuntimeError("authentication failed"), DataContractError("bad schema")])
def test_authentication_and_schema_failures_are_not_swallowed(failure) -> None:
    def operation(**kwargs):
        raise failure

    with pytest.raises(type(failure), match=str(failure)):
        _call_with_retry(operation)


def test_stock_detail_batches_sorted_symbols_in_groups_of_200(monkeypatch) -> None:
    calls = []

    def get_stock_detail(*, symbol, status):
        calls.append((symbol, status))
        return pd.DataFrame()

    symbols = [f"{index:06d}.SZ" for index in range(401, 0, -1)]
    monkeypatch.setattr(panda_adapter.panda_data, "get_stock_detail", get_stock_detail)
    PandaDataGateway().stock_detail(symbols)

    assert [len(symbols) for symbols, _ in calls] == [200, 200, 1]
    assert calls[0][0] == sorted(set(symbols))[:200]
    assert calls[1][0] == sorted(set(symbols))[200:400]
    assert calls[2][0] == sorted(set(symbols))[400:]
    assert all(status is None for _, status in calls)


def test_trade_calendar_forwards_sdk_date_format(monkeypatch) -> None:
    calls = []

    def get_trade_cal(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame({"trade_date": ["20260811"], "is_trading_day": [1]})

    monkeypatch.setattr(panda_adapter.panda_data, "get_trade_cal", get_trade_cal)
    PandaDataGateway().trade_calendar("2026-08-01", "20260811")

    assert calls[0]["start_date"] == "20260801"
    assert calls[0]["end_date"] == "20260811"


def test_trade_list_forwards_iso_date_as_sdk_date(monkeypatch) -> None:
    calls = []

    def get_trade_list(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame()

    monkeypatch.setattr(panda_adapter.panda_data, "get_trade_list", get_trade_list)
    PandaDataGateway().trade_list("2026-08-11")

    assert calls[0]["date"] == "20260811"


def test_index_weights_forwards_sdk_date_format(monkeypatch) -> None:
    calls = []

    def get_index_weights(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame()

    monkeypatch.setattr(
        panda_adapter.panda_data, "get_index_weights", get_index_weights
    )
    PandaDataGateway().index_weights("000300.SH", "2026-01-01", "20260811")

    # Daily constituent snapshots are chunked to stay under the per-response
    # quota; every chunk boundary must still be forwarded as SDK YYYYMMDD, with
    # the first chunk anchored at the requested start and the last at the end.
    assert calls, "index_weights must issue at least one request"
    assert all(
        len(call["start_date"]) == 8 and call["start_date"].isdigit()
        and len(call["end_date"]) == 8 and call["end_date"].isdigit()
        for call in calls
    )
    assert calls[0]["start_date"] == "20260101"
    assert calls[-1]["end_date"] == "20260811"
