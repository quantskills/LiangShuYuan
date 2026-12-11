"""Retry and request partitioning helpers for PandaData calls."""

from __future__ import annotations

from datetime import timedelta
import http.client
import logging
import os
import time
from collections.abc import Callable
from typing import TypeVar

import pandas as pd

from panda_data.exceptions import ServiceError

T = TypeVar("T")
logger = logging.getLogger(__name__)
TOKEN_EXPIRED_CODE = "200004"
RATE_LIMIT_CODES = {"500001", "500010"}


def _env_int(name: str, default: int) -> int:
    """Read a positive integer override from the process environment."""
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw)
    return value if value > 0 else default


def _env_float(name: str, default: float) -> float:
    """Read a non-negative float override from the process environment."""
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = float(raw)
    return value if value >= 0 else default


def date_chunks(
    start_date: str, end_date: str, *, max_calendar_days: int | None = None
) -> list[tuple[str, str]]:
    """Return inclusive date ranges whose endpoint difference is bounded."""
    if max_calendar_days is None:
        max_calendar_days = _env_int("MB_CHUNK_DAYS", 1460)
    if max_calendar_days < 0:
        raise ValueError("max_calendar_days must be non-negative")
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    if start > end:
        raise ValueError("start_date must not be after end_date")
    chunks: list[tuple[str, str]] = []
    current = start
    while current <= end:
        chunk_end = min(current + timedelta(days=max_calendar_days), end)
        chunks.append((current.strftime("%Y%m%d"), chunk_end.strftime("%Y%m%d")))
        current = chunk_end + timedelta(days=1)
    return chunks


def sdk_date(value: str) -> str:
    """Normalize a parseable date to the PandaData SDK format."""
    return pd.Timestamp(value).strftime("%Y%m%d")


def symbol_batches(symbols: list[str], *, batch_size: int | None = None) -> list[list[str]]:
    if batch_size is None:
        batch_size = _env_int("MB_BATCH_SIZE", 200)
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    ordered = sorted(set(symbols))
    return [ordered[i : i + batch_size] for i in range(0, len(ordered), batch_size)]


def _call_with_retry(
    fn: Callable[..., T], *, attempts: int | None = None, base_wait: float | None = None,
    refresh_auth: Callable[[], object] | None = None, **kwargs: object
) -> T:
    if attempts is None:
        attempts = _env_int("MB_RETRY_ATTEMPTS", 6)
    if base_wait is None:
        base_wait = _env_float("MB_RETRY_BASE_WAIT", 1.0)
    max_wait = _env_float("MB_RETRY_MAX_WAIT", 30.0)
    # Per-minute rate limits (code 500010) only clear when the calling window
    # rolls over, so exponential backoff capped at a few seconds never recovers.
    # Wait out a full window instead; overridable for stricter/looser plans.
    rate_limit_wait = _env_float("MB_RATE_LIMIT_WAIT", 60.0)
    if attempts <= 0:
        raise ValueError("attempts must be positive")
    if base_wait < 0:
        raise ValueError("base_wait must not be negative")
    for attempt in range(attempts):
        rate_limited = False
        try:
            return fn(**kwargs)
        except ServiceError as exc:
            message = str(exc)
            code = str(getattr(exc, "code", ""))
            if (code == TOKEN_EXPIRED_CODE or TOKEN_EXPIRED_CODE in message) and attempt + 1 < attempts:
                if refresh_auth is None:
                    raise
                refresh_auth()
                logger.warning("PandaData token expired; re-authenticating")
                continue
            if (
                code not in RATE_LIMIT_CODES
                and not any(rate_code in message for rate_code in RATE_LIMIT_CODES)
            ) or attempt + 1 == attempts:
                raise
            rate_limited = True
            logger.warning("PandaData rate limit; retrying attempt %d", attempt + 2)
        except (TimeoutError, ConnectionError, OSError, http.client.HTTPException):
            if attempt + 1 == attempts:
                raise
            logger.warning("PandaData network error; retrying attempt %d", attempt + 2)
        if rate_limited:
            time.sleep(rate_limit_wait)
        else:
            time.sleep(min(base_wait * 2**attempt, max_wait))
    raise AssertionError("retry loop must return or raise")


__all__ = ["_call_with_retry", "date_chunks", "sdk_date", "symbol_batches"]
