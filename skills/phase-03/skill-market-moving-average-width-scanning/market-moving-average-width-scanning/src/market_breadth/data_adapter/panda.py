"""Concrete PandaData gateway with bounded, retryable requests."""

from __future__ import annotations

import logging
import os
import time

import pandas as pd
import panda_data

from market_breadth.errors import AuthenticationError

from .normalize import (
    normalize_calendar,
    normalize_daily,
    normalize_index_daily,
    normalize_passthrough,
)
from .benchmarks import CANONICAL_BENCHMARK_SYMBOLS
from .retry import _call_with_retry, date_chunks, sdk_date, symbol_batches


benchmark_symbols = CANONICAL_BENCHMARK_SYMBOLS.copy()

logger = logging.getLogger(__name__)

# Symbols per ``get_stock_daily`` request.  Over a full 3-year window plus the
# ~390-day warmup (~3.5 years, ~1103 trading rows per symbol), 30 symbols
# (~33k rows) stays under the ~46k per-response quota with margin so results are
# never silently truncated.  Overridable via ``MB_STOCK_DAILY_BATCH`` for other
# window lengths or plan tiers.
_STOCK_DAILY_BATCH = int(os.environ.get("MB_STOCK_DAILY_BATCH", "30") or "30")

# Calendar days per ``get_index_weights`` request.  Daily constituent snapshots
# for a 500-name index run ~500 rows/day, hitting the ~8k-row quota near 21 days;
# 14 days keeps the largest index under quota.  Overridable via
# ``MB_INDEX_WEIGHTS_CHUNK_DAYS``.
_INDEX_WEIGHTS_CHUNK_DAYS = int(os.environ.get("MB_INDEX_WEIGHTS_CHUNK_DAYS", "14") or "14")


def credentials_from_env() -> tuple[str, str]:
    username = os.environ.get("PANDA_DATA_USERNAME")
    password = os.environ.get("PANDA_DATA_PASSWORD")
    if not username or not password:
        raise AuthenticationError(
            "Set PANDA_DATA_USERNAME and PANDA_DATA_PASSWORD in the process environment"
        )
    return username, password


def _concat_unique(frames: list[pd.DataFrame], keys: list[str]) -> pd.DataFrame:
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    if out.duplicated(keys).any():
        out = out.drop_duplicates(keys, keep="first")
    return out


def _refresh_panda_auth() -> None:
    username, password = credentials_from_env()
    panda_data.init_token(username=username, password=password)


class PandaDataGateway:
    def __init__(self, refresh_auth=None) -> None:
        self._refresh_auth = refresh_auth or _refresh_panda_auth

    def _call(self, fn, **kwargs):
        throttle = float(os.environ.get("MB_THROTTLE_SECONDS", "0") or 0)
        if throttle > 0:
            time.sleep(throttle)
        logger.info("gateway call %s", getattr(fn, "__name__", repr(fn)))
        return _call_with_retry(fn, refresh_auth=self._refresh_auth, **kwargs)

    @classmethod
    def from_environment(cls) -> "PandaDataGateway":
        username, password = credentials_from_env()
        panda_data.init_token(username=username, password=password)
        return cls()

    def trade_calendar(self, start_date: str, end_date: str) -> pd.DataFrame:
        raw = self._call(
            panda_data.get_trade_cal,
            start_date=sdk_date(start_date),
            end_date=sdk_date(end_date),
            exchange="SH",
            is_trading_day=1,
        )
        return normalize_calendar(raw)

    def trade_list(self, date: str) -> pd.DataFrame:
        return normalize_passthrough(
            self._call(panda_data.get_trade_list, date=sdk_date(date), exchange="SH")
        )

    def stock_daily(self, symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
        # Forward-adjusted (前复权 / qfq) closes via ``get_stock_daily_pre``.
        # Moving-average crossings are about a price's position relative to its
        # own history, so ex-dividend/split gaps in an unadjusted series create
        # artificial cross-throughs (e.g. a 10-for-10 split halves the price
        # overnight, spuriously dropping the name below every MA).  The forward-
        # adjusted feed removes those gaps.  Its request signature and response
        # columns (date/symbol/close/trade_status/name) match the unadjusted
        # ``get_stock_daily`` exactly, so ``normalize_daily`` is unchanged.
        #
        # PandaData caps each response at a per-plan row quota (~46k rows), and
        # silently truncates larger result sets.  Over a 3-year window plus the
        # ~390-day warmup (~1103 trading rows per symbol), the batch size must
        # keep ``batch_size * trading_rows`` under quota with margin — 30 symbols
        # (~33k rows) is safe.  The whole window fits one date-chunk (≤5-year SDK
        # limit), so no date fan-out is needed.
        frames: list[pd.DataFrame] = []
        for batch in symbol_batches(symbols, batch_size=_STOCK_DAILY_BATCH):
            raw = self._call(
                panda_data.get_stock_daily_pre,
                symbol=batch,
                start_date=sdk_date(start_date),
                end_date=sdk_date(end_date),
                st=True,
            )
            frames.append(normalize_daily(raw))
        if not frames:
            return pd.DataFrame(columns=["date", "symbol", "close", "trade_status", "name"])
        return _concat_unique(frames, ["date", "symbol"]).sort_values(["symbol", "date"]).reset_index(drop=True)

    def stock_detail(self, symbols: list[str]) -> pd.DataFrame:
        _DETAIL_RENAMES = {
            "listed_date": "list_date",
            "de_listed_date": "delist_date",
        }
        _SENTINEL_DATES = {"0000-00-00", "1900-01-01", ""}
        frames: list[pd.DataFrame] = []
        for batch in symbol_batches(symbols):
            df = normalize_passthrough(
                self._call(panda_data.get_stock_detail, symbol=batch, status=None)
            ).rename(columns=_DETAIL_RENAMES)
            if "delist_date" in df.columns:
                df["delist_date"] = df["delist_date"].where(
                    ~df["delist_date"].astype(str).isin(_SENTINEL_DATES), other=None
                )
            if "list_date" in df.columns:
                df["list_date"] = df["list_date"].where(
                    ~df["list_date"].astype(str).isin(_SENTINEL_DATES), other=None
                )
            frames.append(df)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def index_detail(self) -> pd.DataFrame:
        return normalize_passthrough(
            self._call(panda_data.get_index_detail, symbol=None, status=1)
        )

    def index_weights(self, index_symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
        _WEIGHTS_RENAMES = {"stock_symbol": "symbol", "index_symbol": "index"}
        # ``get_index_weights`` returns a daily snapshot per constituent, so a
        # 500-name index (zz500) yields ~500 rows/day and the per-plan quota
        # (~8k rows) is reached at ~21 calendar days.  A 14-day chunk (~5.5k rows
        # for the largest index) stays safely under quota while roughly halving
        # the call count versus the previous 7-day chunking.
        frames: list[pd.DataFrame] = []
        for chunk_start, chunk_end in date_chunks(
            start_date, end_date, max_calendar_days=_INDEX_WEIGHTS_CHUNK_DAYS
        ):
            raw = self._call(
                panda_data.get_index_weights,
                index_symbol=index_symbol,
                start_date=chunk_start,
                end_date=chunk_end,
            )
            df = normalize_passthrough(raw).rename(columns=_WEIGHTS_RENAMES)
            if "date" in df.columns:
                df["date"] = pd.to_datetime(df["date"].astype(str), format="%Y%m%d", errors="coerce").dt.strftime("%Y-%m-%d")
            frames.append(df)
        if not frames:
            return pd.DataFrame()
        out = pd.concat(frames, ignore_index=True)
        key_cols = [c for c in ("date", "symbol") if c in out.columns]
        if key_cols and out.duplicated(key_cols).any():
            out = out.drop_duplicates(key_cols, keep="last")
        return out

    def index_daily(self, symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        for batch in symbol_batches(symbols):
            for chunk_start, chunk_end in date_chunks(start_date, end_date):
                raw = self._call(
                    panda_data.get_index_daily,
                    symbol=batch,
                    start_date=chunk_start,
                    end_date=chunk_end,
                )
                frames.append(normalize_index_daily(raw))
        return _concat_unique(frames, ["date", "symbol"]).sort_values(["symbol", "date"]).reset_index(drop=True) if frames else pd.DataFrame(columns=["date", "symbol", "close"])


__all__ = ["PandaDataGateway", "benchmark_symbols", "credentials_from_env"]
