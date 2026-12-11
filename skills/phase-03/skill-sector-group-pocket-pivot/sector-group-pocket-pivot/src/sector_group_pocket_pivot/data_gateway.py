"""Small, credential-safe boundary around the optional PandaData SDK."""

from __future__ import annotations

import importlib
import os
from collections.abc import Mapping, Sequence
from typing import Any

from .errors import GatewayError

_USERNAME_VARIABLE = "PANDA_DATA_USERNAME"
_PASSWORD_VARIABLE = "PANDA_DATA_PASSWORD"
_RETRYABLE_ERRORS = (ConnectionError, TimeoutError, OSError)


def _load_sdk() -> Any:
    """Load the optional SDK only when an online gateway is requested."""
    try:
        return importlib.import_module("panda_data")
    except ImportError:
        raise GatewayError("PandaData SDK is unavailable") from None


def _authenticated_sdk(sdk: Any, username: str, password: str) -> Any:
    """Authenticate the module-level SDK through its documented entry point."""
    init_token = getattr(sdk, "init_token", None)
    if not callable(init_token):
        raise TypeError("PandaData SDK does not expose init_token")
    init_token(username=username, password=password)
    return sdk


def _symbols(symbols: Sequence[str] | str) -> list[str] | str:
    if isinstance(symbols, str):
        return symbols
    return [str(symbol) for symbol in symbols]


def _gateway_error(message: str) -> GatewayError:
    """Construct a sanitized error outside any active exception context."""
    return GatewayError(message)


class PandaDataGateway:
    """Credential-safe, retry-bounded access to PandaData interfaces.

    The gateway deliberately returns SDK responses unchanged. Normalization and
    point-in-time decisions belong to the domain layer, not this network edge.
    """

    def __init__(
        self,
        sdk: Any,
        username: str,
        password: str,
        *,
        max_retries: int = 2,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        self._sdk = sdk
        self._max_retries = max_retries

    @classmethod
    def from_environment(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        max_retries: int = 2,
    ) -> PandaDataGateway:
        values = os.environ if environ is None else environ
        username = values.get(_USERNAME_VARIABLE, "")
        password = values.get(_PASSWORD_VARIABLE, "")
        if not username or not password:
            raise GatewayError("PandaData credentials are required")
        try:
            sdk = _authenticated_sdk(_load_sdk(), username, password)
        except Exception:  # noqa: BLE001 - initialization failures must be sanitized.
            sdk = None
        else:
            return cls(sdk, username, password, max_retries=max_retries)
        raise _gateway_error("PandaData SDK initialization failed") from None

    def _request(self, interface: str, date_range: str, **kwargs: object) -> Any:
        method = getattr(self._sdk, interface, None)
        if not callable(method):
            raise GatewayError(f"PandaData interface {interface} is unavailable for {date_range}")

        for attempt in range(self._max_retries + 1):
            try:
                return method(**kwargs)
            except _RETRYABLE_ERRORS:
                if attempt == self._max_retries:
                    break
            except Exception:  # noqa: BLE001 - SDK failures must be sanitized at the boundary.
                break
        raise GatewayError(f"PandaData {interface} failed for {date_range}")

    def trade_calendar(self, start_date: str, end_date: str) -> Any:
        return self._request(
            "get_trade_cal",
            f"{start_date}..{end_date}",
            start_date=start_date,
            end_date=end_date,
        )

    def trade_list(self, date: str) -> Any:
        return self._request("get_trade_list", date, date=date)

    def stock_bars(
        self, symbols: Sequence[str] | str, start_date: str, end_date: str
    ) -> tuple[Any, Any]:
        # Two feeds are pulled and returned together:
        #   * get_stock_daily      -> unadjusted (raw) bars
        #   * get_stock_daily_pre  -> forward-adjusted (前复权 / qfq) bars
        # The domain layer analyzes PRICE on the adjusted feed (base construction,
        # contraction, pivot location, MA extension, ATR-required return) and
        # analyzes VOLUME/AMOUNT on the raw feed (volume should never be
        # back-adjusted; liquidity gates use true traded value). The raw feed also
        # drives corporate-action consistency checks (align_bars /
        # corporate_action_mismatch_symbols) that reject symbols whose adjustment
        # factors disagree.
        #
        # Note on `st=True`: the market-breadth reference passes st=True to
        # get_stock_daily_pre, but it pulls only that single feed. Here the two
        # feeds are joined one-to-one in align_bars (how="outer" + a "both" guard
        # that raises on any unmatched symbol/date). Passing st=True to only one
        # feed would desync the symbol sets and break that join; passing it to
        # both would merely widen the candidate set with ST/delisted names that
        # eligible_symbols filters out anyway — no change to emitted signals, just
        # extra rows against the row quota. So it is deliberately omitted.
        symbol = _symbols(symbols)
        date_range = f"{start_date}..{end_date}"
        raw = self._request(
            "get_stock_daily",
            date_range,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
        )
        adjusted = self._request(
            "get_stock_daily_pre",
            date_range,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
        )
        return raw, adjusted

    def stock_detail(self, symbols: Sequence[str] | str) -> Any:
        symbol: str | list[str]
        if isinstance(symbols, str):
            symbol = symbols
        else:
            symbol = [str(item) for item in symbols]
        return self._request(
            "get_stock_detail",
            str(symbol)[:60],
            symbol=symbol,
            fields=[],
            status=None,
        )

    def status_changes(self, symbols: Sequence[str] | str, start_date: str, end_date: str) -> Any:
        # get_stock_status_change does not accept comma-joined symbol lists;
        # fetch the full market and let the caller filter.
        return self._request(
            "get_stock_status_change",
            f"{start_date}..{end_date}",
            symbol=None,
            start_date=start_date,
            end_date=end_date,
        )

    def industry_constituents(
        self,
        industry_code: str | None = None,
        stock_symbol: str | None = None,
        level: str | None = None,
    ) -> Any:
        return self._request(
            "get_industry_constituents",
            industry_code or stock_symbol or "selectors",
            industry_code=industry_code,
            stock_symbol=stock_symbol,
            level=level,
            fields=[],
        )

    def industry_detail(self, level: str | None = None) -> Any:
        return self._request(
            "get_industry_detail",
            level or "all levels",
            level=level,
            fields=[],
        )

    def share_float(self, symbols: Sequence[str] | str, start_date: str, end_date: str) -> Any:
        return self._request(
            "get_share_float",
            f"{start_date}..{end_date}",
            symbol=_symbols(symbols),
            start_date=start_date,
            end_date=end_date,
        )
