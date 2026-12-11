"""Validated, JSON-native daily market-state output."""

from __future__ import annotations

import json
import math
import os
import tempfile
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

import jsonschema
from jsonschema import FormatChecker
import numpy as np
import pandas as pd


SCHEMA_PATH = Path(__file__).parents[3] / "references" / "market_state.schema.json"


def _native(value: Any) -> Any:
    if isinstance(value, pd.DataFrame):
        return [_native(row) for row in value.to_dict(orient="records")]
    if isinstance(value, pd.Series):
        return [_native(item) for item in value.tolist()]
    if isinstance(value, dict):
        return {str(key): _native(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_native(item) for item in value]
    if isinstance(value, set):
        values = [_native(item) for item in value]
        return sorted(values, key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    if isinstance(value, Enum):
        return _native(value.value)
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if value is pd.NA or (isinstance(value, float) and not math.isfinite(value)):
        return None
    if isinstance(value, np.generic):
        return _native(value.item())
    return value


def _settings_value(settings: Any, name: str) -> Any:
    if isinstance(settings, dict):
        return settings[name]
    return getattr(settings, name)


def build_daily_payload(
    date: str,
    settings: Any,
    benchmark_symbols: Any,
    universes: Any,
    comparisons: Any,
    spreads: Any,
    cross_state: Any,
    quality: Any,
    generated_at: str | None = None,
) -> dict[str, object]:
    payload = {
        "date": date,
        "data_version": _settings_value(settings, "data_version"),
        "rule_version": _settings_value(settings, "rule_version"),
        "price_mode": _settings_value(settings, "price_mode"),
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(),
        "benchmark_symbols": benchmark_symbols,
        "universes": universes,
        "index_comparison": comparisons,
        "pairwise_spreads": spreads,
        "cross_universe_state": cross_state,
        "data_quality": quality,
    }
    native = _native(payload)
    _validate_payload(native)
    return native


def _load_schema() -> dict[str, object]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def write_daily_payload(payload: dict[str, object], schema: dict[str, object], path: Path) -> None:
    native = _native(payload)
    jsonschema.validate(native, schema, format_checker=FormatChecker())
    _validate_evidence(native, schema)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        os.close(descriptor)
        temporary.write_bytes(_canonical_json_bytes(native))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _validate_evidence(value: Any, schema: dict[str, object]) -> None:
    if "$defs" not in schema or "evidence_item" not in schema["$defs"]:
        return
    evidence_schema = schema["$defs"]["evidence_item"]
    validator = jsonschema.Draft202012Validator(evidence_schema, format_checker=FormatChecker())

    def walk(item: Any) -> None:
        if isinstance(item, dict):
            if "evidence" in item and isinstance(item["evidence"], list):
                for evidence in item["evidence"]:
                    if isinstance(evidence, dict):
                        validator.validate(evidence)
            for child in item.values():
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)

    walk(value)


def _validate_payload(payload: dict[str, object]) -> None:
    schema = _load_schema()
    jsonschema.validate(payload, schema, format_checker=FormatChecker())
    _validate_evidence(payload, schema)


def _canonical_json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
