from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from sector_group_pocket_pivot.data_gateway import PandaDataGateway
from sector_group_pocket_pivot.errors import GatewayError


@dataclass
class FakeSDK:
    calls: list[str] = field(default_factory=list)
    call_kwargs: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    failures: dict[str, int] = field(default_factory=dict)

    def _response(self, name: str, **kwargs: object) -> dict[str, object]:
        self.calls.append(name)
        self.call_kwargs.append((name, kwargs))
        remaining = self.failures.get(name, 0)
        if remaining:
            self.failures[name] = remaining - 1
            raise ConnectionError("transport failed")
        return {"interface": name, "kwargs": kwargs}

    def __getattr__(self, name: str):
        if name.startswith("get_"):
            return lambda **kwargs: self._response(name, **kwargs)
        raise AttributeError(name)


def test_missing_credentials_fail_without_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PANDA_DATA_USERNAME", raising=False)
    monkeypatch.delenv("PANDA_DATA_PASSWORD", raising=False)
    with pytest.raises(GatewayError, match="credentials") as error:
        PandaDataGateway.from_environment()
    assert "PANDA_DATA_PASSWORD" not in str(error.value)


def test_environment_credentials_are_not_in_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PANDA_DATA_USERNAME", "user")
    monkeypatch.setenv("PANDA_DATA_PASSWORD", "secret")
    monkeypatch.setattr(
        "sector_group_pocket_pivot.data_gateway._load_sdk",
        lambda: (_ for _ in ()).throw(ImportError("sdk unavailable")),
    )
    with pytest.raises(GatewayError) as error:
        PandaDataGateway.from_environment()
    assert "user" not in str(error.value)
    assert "secret" not in str(error.value)


def test_sdk_is_loaded_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    loaded = False
    token_calls: list[dict[str, str]] = []

    class TokenSDK(FakeSDK):
        def init_token(self, **kwargs: str) -> None:
            token_calls.append(kwargs)

    def load_sdk() -> object:
        nonlocal loaded
        loaded = True
        return TokenSDK()

    monkeypatch.setattr("sector_group_pocket_pivot.data_gateway._load_sdk", load_sdk)
    gateway = PandaDataGateway.from_environment(
        {"PANDA_DATA_USERNAME": "user", "PANDA_DATA_PASSWORD": "secret"}
    )
    assert loaded is True
    assert token_calls == [{"username": "user", "password": "secret"}]
    assert gateway is not None


def test_sdk_initialization_error_has_no_chained_credential_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenSDK:
        def init_token(self, **kwargs: str) -> None:
            raise RuntimeError(f"login failed for credential {kwargs['password']}")

    monkeypatch.setattr("sector_group_pocket_pivot.data_gateway._load_sdk", lambda: BrokenSDK())
    with pytest.raises(GatewayError) as error:
        PandaDataGateway.from_environment(
            {"PANDA_DATA_USERNAME": "user", "PANDA_DATA_PASSWORD": "secret"}
        )
    assert error.value.__cause__ is None
    assert error.value.__context__ is None
    assert "secret" not in str(error.value)


def test_daily_requests_both_price_modes() -> None:
    fake_sdk = FakeSDK()
    gateway = PandaDataGateway(fake_sdk, "user", "secret")
    result = gateway.stock_bars(["000001.SZ"], "20260101", "20260812")
    assert fake_sdk.calls == ["get_stock_daily", "get_stock_daily_pre"]
    assert [item["interface"] for item in result] == ["get_stock_daily", "get_stock_daily_pre"]


def test_documented_interfaces_preserve_responses() -> None:
    fake_sdk = FakeSDK()
    gateway = PandaDataGateway(fake_sdk, "user", "secret")

    assert gateway.trade_calendar("20260101", "20260131")["interface"] == "get_trade_cal"
    assert gateway.trade_list("20260131")["interface"] == "get_trade_list"
    assert gateway.stock_detail(["000001.SZ"])["interface"] == "get_stock_detail"
    assert (
        gateway.status_changes("000001.SZ", "20260101", "20260131")["interface"]
        == "get_stock_status_change"
    )
    assert (
        gateway.industry_constituents(industry_code="801780", level="L2")["interface"]
        == "get_industry_constituents"
    )
    assert gateway.industry_detail(level="L2")["interface"] == "get_industry_detail"
    assert (
        gateway.share_float(["000001.SZ"], "20260101", "20260131")["interface"] == "get_share_float"
    )


def test_documented_reference_call_shapes() -> None:
    fake_sdk = FakeSDK()
    gateway = PandaDataGateway(fake_sdk, "user", "secret")

    gateway.stock_detail(["000001.SZ", "000002.SZ"])
    gateway.industry_constituents(stock_symbol="000001.SZ", level="L2")
    gateway.industry_detail(level="L1")

    assert fake_sdk.calls[-3:] == [
        "get_stock_detail",
        "get_industry_constituents",
        "get_industry_detail",
    ]
    assert fake_sdk.call_kwargs[-3:] == [
        (
            "get_stock_detail",
            {"symbol": ["000001.SZ", "000002.SZ"], "fields": [], "status": None},
        ),
        (
            "get_industry_constituents",
            {"industry_code": None, "stock_symbol": "000001.SZ", "level": "L2", "fields": []},
        ),
        ("get_industry_detail", {"level": "L1", "fields": []}),
    ]


def test_retry_is_bounded_for_transport_failure() -> None:
    fake_sdk = FakeSDK(failures={"get_trade_cal": 2})
    gateway = PandaDataGateway(fake_sdk, "user", "secret", max_retries=2)
    result = gateway.trade_calendar("20260101", "20260131")
    assert result["interface"] == "get_trade_cal"
    assert fake_sdk.calls == ["get_trade_cal", "get_trade_cal", "get_trade_cal"]


def test_non_retryable_failure_is_wrapped_without_secret() -> None:
    class BrokenSDK:
        def get_trade_list(self, **kwargs: object) -> None:
            raise ValueError("bad response")

    gateway = PandaDataGateway(BrokenSDK(), "user", "secret")
    with pytest.raises(GatewayError, match="get_trade_list.*20260131") as error:
        gateway.trade_list("20260131")
    assert "secret" not in str(error.value)
