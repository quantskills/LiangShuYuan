"""Immutable registration of baselines computed from production-result history."""

from __future__ import annotations

import json
from pathlib import Path
from statistics import mean, median, pstdev
from typing import Any, Iterable, Mapping

from common.canonical import atomic_write_json, read_json, stable_hash
from common.locking import exclusive_lock
from common.timeutils import iso_utc
from common.timeutils import parse_date

from alpha_health_monitor.scripts.monitor import (
    REQUIRED,
    _quantile,
    _signal_sort_key,
    _signal_set,
    read_parquet,
    validate_input,
)


class BaselineValidationError(ValueError):
    """Raised when history is not a valid production-result sample."""


class BaselineExistsError(BaselineValidationError):
    """Raised when a registered alpha/version would be overwritten."""


class BaselineNotFoundError(KeyError):
    """Raised when a requested registered baseline is absent."""


def _rows_from_payload(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, Mapping):
        payload = payload.get("rows", payload.get("data", payload.get("results", [])))
    if hasattr(payload, "to_dict") and not isinstance(payload, (list, tuple, dict)):
        payload = payload.to_dict(orient="records")
    if not isinstance(payload, list) or not all(isinstance(row, Mapping) for row in payload):
        raise BaselineValidationError("each history batch must be a list of row dictionaries")
    return [dict(row) for row in payload]


def _read_batch(batch: Any) -> list[dict[str, Any]]:
    if isinstance(batch, (str, Path)):
        source = Path(batch)
        if source.suffix.lower() == ".parquet":
            return read_parquet(source)
        if source.suffix.lower() in {".json", ".jsonl"}:
            if source.suffix.lower() == ".jsonl":
                return [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
            return _rows_from_payload(json.loads(source.read_text(encoding="utf-8")))
        raise BaselineValidationError(f"unsupported history format: {source.suffix or '<none>'}")
    return _rows_from_payload(batch)


def _coerce_batches(history_batches: Any) -> list[list[dict[str, Any]]]:
    if isinstance(history_batches, (str, Path, Mapping)):
        return [_read_batch(history_batches)]
    if hasattr(history_batches, "to_dict") and not isinstance(history_batches, (list, tuple)):
        return [_rows_from_payload(history_batches)]
    if not isinstance(history_batches, Iterable):
        raise BaselineValidationError("history_batches must be an iterable of production-result batches")
    items = list(history_batches)
    if not items:
        raise BaselineValidationError("history_batches must contain at least one production batch")
    if all(isinstance(item, Mapping) for item in items):
        return [[dict(item) for item in items]]
    return [_read_batch(item) for item in items]


def _schema(rows: list[dict[str, Any]]) -> dict[str, Any]:
    fields = sorted({key for row in rows for key in row})
    types: dict[str, list[str]] = {}
    for field in fields:
        types[field] = sorted({type(row[field]).__name__ for row in rows if field in row and row[field] is not None})
    return {
        "fields": fields,
        "required_fields": sorted(REQUIRED),
        "optional_fields": sorted(set(fields) - REQUIRED),
        "observed_types": types,
    }


def _normalized_date(value: Any) -> str:
    return parse_date(value).isoformat()


def _signal_label(value: Any) -> str:
    # Keep string labels readable while preventing int/string key collisions.
    return value if isinstance(value, str) else f"{type(value).__name__}:{value}"


def _statistics(
    rows: list[dict[str, Any]],
    active_signals: set[Any],
    *,
    batches: list[list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Compute distribution statistics globally but counts/quantiles per batch first."""
    values = [float(row["factor_value"]) for row in rows]
    if batches is None:
        by_date: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_date.setdefault(_normalized_date(row["data_date"]), []).append(row)
        units = [by_date[key] for key in sorted(by_date)]
    else:
        units = [list(batch) for batch in batches if batch]
    probabilities = (0.05, 0.25, 0.5, 0.75, 0.95)
    daily: list[dict[str, Any]] = []
    for unit in units:
        unit_values = [float(row["factor_value"]) for row in unit]
        unit_dates = sorted({_normalized_date(row["data_date"]) for row in unit})
        daily.append(
            {
                "data_date": unit_dates[0] if len(unit_dates) == 1 else unit_dates,
                "row_count": len(unit),
                "active_signal_count": sum(1 for row in unit if row["signal"] in active_signals),
                "unique_asset_count": len({row["asset_id"] for row in unit}),
                "quantiles": {str(probability): _quantile(unit_values, probability) for probability in probabilities},
            }
        )
    daily_row_counts = [int(item["row_count"]) for item in daily]
    daily_active_counts = [int(item["active_signal_count"]) for item in daily]
    daily_asset_counts = [int(item["unique_asset_count"]) for item in daily]
    dates = sorted({_normalized_date(row["data_date"]) for row in rows})
    signal_counts: dict[str, int] = {}
    for row in rows:
        label = _signal_label(row["signal"])
        signal_counts[label] = signal_counts.get(label, 0) + 1
    ordered_signal_counts = dict(sorted(signal_counts.items(), key=lambda item: _signal_sort_key(item[0])))
    quantiles = {
        str(probability): mean(item["quantiles"][str(probability)] for item in daily)
        for probability in probabilities
    }
    row_median = median(daily_row_counts)
    active_median = median(daily_active_counts)
    asset_median = median(daily_asset_counts)
    return {
        "row_count": row_median,
        "row_count_mean": mean(daily_row_counts),
        "row_count_median": row_median,
        "signal_count": row_median,
        "signal_count_mean": mean(daily_row_counts),
        "signal_count_median": row_median,
        "active_signal_count": active_median,
        "active_signal_count_mean": mean(daily_active_counts),
        "active_signal_count_median": active_median,
        "unique_asset_count": asset_median,
        "unique_asset_count_mean": mean(daily_asset_counts),
        "unique_asset_count_median": asset_median,
        "universe_size": max(daily_asset_counts, default=0),
        "mean": mean(values),
        "std": pstdev(values) if len(values) > 1 else 0.0,
        "min": min(values),
        "max": max(values),
        "quantiles": quantiles,
        "pooled_quantiles": {
            str(probability): _quantile(values, probability) for probability in probabilities
        },
        "signal_counts": ordered_signal_counts,
        "active_signals": sorted(active_signals, key=_signal_sort_key),
        "history_total_rows": len(rows),
        "history_batch_count": len(units),
        "history_date_count": len(dates),
        "history_dates": dates,
        "daily": daily,
    }


def _registry_versions(registry: Mapping[str, Any], alpha_name: str) -> dict[str, Any]:
    baselines = registry.get("baselines", {})
    if not isinstance(baselines, Mapping):
        raise BaselineValidationError("baseline registry baselines must be an object")
    alpha = baselines.get(alpha_name, {})
    if not isinstance(alpha, Mapping):
        raise BaselineValidationError("baseline registry alpha entry must be an object")
    versions = alpha.get("versions", alpha)
    if not isinstance(versions, Mapping):
        raise BaselineValidationError("baseline registry versions must be an object")
    return dict(versions)


def register_baseline(
    history_batches: Any,
    alpha_name: str,
    version: str,
    registry_path: str | Path,
    *,
    source: Any = None,
    data_range: Mapping[str, Any] | None = None,
    active_signals: Iterable[Any] = ("buy", "sell"),
    registration_version: str | None = None,
    registered_version: str | None = None,
    schema: Mapping[str, Any] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Register an immutable baseline from caller-provided production history.

    A second registration for the same alpha/version raises
    :class:`BaselineExistsError`; an explicit update therefore uses a new
    alpha version and leaves this entry untouched.
    """
    if not isinstance(alpha_name, str) or not alpha_name.strip():
        raise BaselineValidationError("alpha_name must be a non-empty string")
    if not isinstance(version, str) or not version.strip():
        raise BaselineValidationError("version must be a non-empty string")
    alpha_name = alpha_name.strip()
    version = version.strip()
    if registration_version is not None and registered_version is not None and registration_version != registered_version:
        raise BaselineValidationError("registration_version and registered_version must match")
    requested_registration_version = registration_version or registered_version
    active_signal_set = _signal_set(active_signals)
    batches = _coerce_batches(history_batches)
    all_rows: list[dict[str, Any]] = []
    batch_ranges: list[dict[str, Any]] = []
    expected_schema: dict[str, Any] | None = None
    seen_keys: set[tuple[Any, ...]] = set()
    for batch_index, batch in enumerate(batches):
        if not batch:
            raise BaselineValidationError(f"history batch {batch_index} is empty")
        try:
            validate_input(batch, strict=True)
        except (TypeError, ValueError) as exc:
            raise BaselineValidationError(f"history batch {batch_index} is not valid production data: {exc}") from exc
        batch_schema = _schema(batch)
        if expected_schema is None:
            expected_schema = batch_schema
        elif batch_schema["fields"] != expected_schema["fields"]:
            raise BaselineValidationError("history batches have different schema fields")
        elif batch_schema.get("observed_types") != expected_schema.get("observed_types"):
            raise BaselineValidationError("history batches have different schema dtypes")
        dates = sorted({_normalized_date(row["data_date"]) for row in batch})
        if len(dates) != 1:
            raise BaselineValidationError("each history batch must contain exactly one normalized data_date")
        batch_ranges.append({"batch_index": batch_index, "start": dates[0], "end": dates[-1], "dates": dates, "row_count": len(batch)})
        for row in batch:
            if row["alpha_name"] != alpha_name or row["version"] != version:
                raise BaselineValidationError("history rows must match the registered alpha_name and version")
            key = (row["alpha_name"], row["version"], _normalized_date(row["data_date"]), row["asset_id"])
            if key in seen_keys:
                raise BaselineValidationError(f"duplicate production observation in history: {key!r}")
            seen_keys.add(key)
        all_rows.extend(batch)
    if not all_rows or expected_schema is None:
        raise BaselineValidationError("history must contain production rows")
    if schema is not None:
        requested_fields = schema.get("fields") if isinstance(schema, Mapping) else None
        if requested_fields is not None and set(requested_fields) != set(expected_schema["fields"]):
            raise BaselineValidationError("provided schema fields do not match history")

    dates = sorted({_normalized_date(row["data_date"]) for row in all_rows})
    actual_range: dict[str, Any] = {
        "start": dates[0],
        "end": dates[-1],
        "dates": dates,
        "batch_count": len(batches),
        "row_count": len(all_rows),
        "batches": batch_ranges,
    }
    if data_range is not None:
        actual_range["requested"] = dict(data_range)
    source_value = source if source is not None else "caller-provided production result history"
    statistics = _statistics(all_rows, active_signal_set, batches=batches)
    registered_schema = dict(expected_schema)
    if schema is not None:
        registered_schema.update(dict(schema))
    registered_schema["fields"] = list(expected_schema["fields"])
    registered_schema["observed_types"] = dict(expected_schema["observed_types"])
    entry_without_registration = {
        "schema_version": "1.0",
        "alpha_name": alpha_name,
        "version": version,
        "source": source_value,
        "data_range": actual_range,
        "schema": registered_schema,
        "statistics": statistics,
        "baseline": statistics,
        "metadata": dict(metadata or {}),
    }
    generated_registration_version = f"baseline-{stable_hash(entry_without_registration)[:12]}"
    final_registration_version = requested_registration_version or generated_registration_version
    if not isinstance(final_registration_version, str) or not final_registration_version.strip():
        raise BaselineValidationError("registration_version must be a non-empty string")
    entry = {
        **entry_without_registration,
        "registration_version": final_registration_version.strip(),
        "registered_version": final_registration_version.strip(),
        "registered_at": iso_utc(),
    }

    destination = Path(registry_path)
    lock_path = Path(f"{destination}.lock")
    with exclusive_lock(lock_path):
        registry = read_json(destination, default={}) or {}
        if not isinstance(registry, Mapping):
            raise BaselineValidationError("baseline registry must be a JSON object")
        registry = dict(registry)
        registry.setdefault("schema_version", "1.0")
        registry.setdefault("baselines", {})
        versions = _registry_versions(registry, alpha_name)
        if version in versions:
            raise BaselineExistsError(f"baseline already registered for {alpha_name}/{version}; use a new version")
        baselines = dict(registry["baselines"])
        alpha_entry = baselines.get(alpha_name)
        if not isinstance(alpha_entry, Mapping) or "versions" not in alpha_entry:
            alpha_entry = {"versions": versions}
        else:
            alpha_entry = dict(alpha_entry)
            alpha_entry["versions"] = dict(alpha_entry.get("versions", {}))
        alpha_entry["versions"][version] = entry
        baselines[alpha_name] = alpha_entry
        registry["baselines"] = baselines
        atomic_write_json(destination, registry)
    return entry


def load_baseline(registry_path: str | Path, alpha_name: str, version: str) -> dict[str, Any]:
    """Load one immutable registered alpha/version baseline entry."""
    destination = Path(registry_path)
    registry = read_json(destination, default=None)
    if registry is None:
        raise BaselineNotFoundError(f"baseline registry not found: {destination}")
    if not isinstance(registry, Mapping):
        raise BaselineValidationError("baseline registry must be a JSON object")
    versions = _registry_versions(registry, alpha_name)
    entry = versions.get(version)
    if not isinstance(entry, Mapping):
        raise BaselineNotFoundError(f"baseline not registered for {alpha_name}/{version}")
    return json.loads(json.dumps(entry, ensure_ascii=False))


__all__ = [
    "BaselineExistsError",
    "BaselineNotFoundError",
    "BaselineValidationError",
    "load_baseline",
    "register_baseline",
]
