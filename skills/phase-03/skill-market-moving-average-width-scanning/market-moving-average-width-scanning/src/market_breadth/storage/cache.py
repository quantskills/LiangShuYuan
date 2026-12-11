"""Stable keys for resumable endpoint-response cache entries."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import date as date_type
from pathlib import Path
from typing import Any

from market_breadth.errors import DataContractError


def cache_key(
    endpoint: str,
    params: dict[str, Any],
    data_contract_version: str,
    schema_version: str = "schema-v1",
    *,
    rule_revision: str | None = None,
    data_revision: str | None = None,
    source_revision: str | None = None,
    date_start: str | None = None,
    date_end: str | None = None,
    rule_version: str | None = None,
    data_version: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> str:
    rule_revision = rule_revision or rule_version
    data_revision = data_revision or data_version or data_contract_version
    date_start = date_start or start_date
    date_end = date_end or end_date
    payload = {
        "endpoint": endpoint,
        "params": params,
        "data_contract_version": data_contract_version,
        "schema_version": schema_version,
        "rule_revision": rule_revision,
        "data_revision": data_revision,
        "source_revision": source_revision,
        "date_start": date_start,
        "date_end": date_end,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _cache_path(root: Path, key: str) -> Path:
    return root / "entries" / f"{key}.json"


def validate_cache(
    envelope: object,
    endpoint: str,
    params: dict[str, Any],
    data_contract_version: str,
    schema_version: str = "schema-v1",
    *,
    rule_revision: str | None = None,
    data_revision: str | None = None,
    source_revision: str | None = None,
    date_start: str | None = None,
    date_end: str | None = None,
    require_date_range: bool = False,
    infer_date_range: bool = False,
    rule_version: str | None = None,
    data_version: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> bool:
    """Validate the complete cache envelope identity before using its payload."""
    rule_revision = rule_revision or rule_version
    data_revision = data_revision or data_version or data_contract_version
    date_start = date_start or start_date
    date_end = date_end or end_date
    if not isinstance(envelope, dict):
        raise DataContractError("cache envelope must be a JSON object")
    if infer_date_range:
        date_start = envelope.get("date_start")
        date_end = envelope.get("date_end")
    if require_date_range and (not isinstance(date_start, str) or not isinstance(date_end, str)):
        return False
    if (date_start is None) != (date_end is None):
        return False
    if date_start is not None and date_end is not None:
        try:
            parsed_start = date_type.fromisoformat(date_start)
            parsed_end = date_type.fromisoformat(date_end)
        except (TypeError, ValueError):
            return False
        if parsed_start.isoformat() != date_start or parsed_end.isoformat() != date_end:
            return False
        if parsed_start > parsed_end:
            return False
    expected = {
        "cache_key": cache_key(
            endpoint, params, data_contract_version, schema_version,
            rule_revision=rule_revision, data_revision=data_revision,
            source_revision=source_revision, date_start=date_start, date_end=date_end,
        ),
        "endpoint": endpoint,
        "params": params,
        "data_contract_version": data_contract_version,
        "schema_version": schema_version,
        "rule_revision": rule_revision,
        "data_revision": data_revision,
        "source_revision": source_revision,
        "date_start": date_start,
        "date_end": date_end,
    }
    return all(envelope.get(name) == value for name, value in expected.items())


def write_cache(
    root: Path,
    endpoint: str,
    params: dict[str, Any],
    data_contract_version: str,
    payload: Any,
    schema_version: str = "schema-v1",
    *,
    rule_revision: str | None = None,
    data_revision: str | None = None,
    source_revision: str | None = None,
    date_start: str | None = None,
    date_end: str | None = None,
    metadata: dict[str, Any] | None = None,
    rule_version: str | None = None,
    data_version: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> Path:
    """Atomically write one versioned endpoint response to the offline cache."""
    rule_revision = rule_revision or rule_version
    data_revision = data_revision or data_version or data_contract_version
    date_start = date_start or start_date
    date_end = date_end or end_date
    key = cache_key(
        endpoint, params, data_contract_version, schema_version,
        rule_revision=rule_revision, data_revision=data_revision,
        source_revision=source_revision, date_start=date_start, date_end=date_end,
    )
    path = _cache_path(root, key)
    envelope = {
        "cache_key": key,
        "endpoint": endpoint,
        "params": params,
        "data_contract_version": data_contract_version,
        "schema_version": schema_version,
        "rule_revision": rule_revision,
        "data_revision": data_revision,
        "source_revision": source_revision,
        "date_start": date_start,
        "date_end": date_end,
        "metadata": metadata or {},
        "payload": payload,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.close(descriptor)
        temporary.write_text(json.dumps(envelope, ensure_ascii=False, sort_keys=True, default=str), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def read_cache(
    root: Path,
    endpoint: str,
    params: dict[str, Any],
    data_contract_version: str,
    schema_version: str = "schema-v1",
    *,
    rule_revision: str | None = None,
    data_revision: str | None = None,
    source_revision: str | None = None,
    date_start: str | None = None,
    date_end: str | None = None,
    rule_version: str | None = None,
    data_version: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> Any | None:
    """Return a cache payload only when its complete contract envelope matches."""
    rule_revision = rule_revision or rule_version
    data_revision = data_revision or data_version or data_contract_version
    date_start = date_start or start_date
    date_end = date_end or end_date
    key = cache_key(
        endpoint, params, data_contract_version, schema_version,
        rule_revision=rule_revision, data_revision=data_revision,
        source_revision=source_revision, date_start=date_start, date_end=date_end,
    )
    path = _cache_path(root, key)
    if not path.exists():
        return None
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
        if not validate_cache(
            envelope, endpoint, params, data_contract_version, schema_version,
            rule_revision=rule_revision, data_revision=data_revision,
            source_revision=source_revision, date_start=date_start, date_end=date_end,
        ):
            return None
        return envelope["payload"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError, DataContractError):
        return None
