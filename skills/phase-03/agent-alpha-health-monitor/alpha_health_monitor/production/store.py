"""Local BUILD result storage for the Alpha health monitor.

This module is deliberately independent from the monitor and from every data
SDK.  It accepts an already-created monitor report, stores one fixed-schema
row, and provides a read-only equality-filter query over the resulting
Parquet database.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from common.canonical import canonicalize
from common.locking import exclusive_lock


DEFAULT_BUILD_ID = "alpha_health_monitor"
DEFAULT_BUILD_ID_NOTE = (
    "alpha_health_monitor is a local build id, not an active formal production number."
)
HEALTH_SUMMARY_TARGET_ID = "health_summary"
HEALTH_SUMMARY_RESULT_TYPE = "health_summary"

BUILD_REQUIRED_FIELDS = (
    "build_id",
    "build_name",
    "result_type",
    "result_value",
    "data_version",
    "update_time",
)

BUILD_COLUMNS = (
    "build_id",
    "build_name",
    "result_type",
    "result_value",
    "data_version",
    "update_time",
    "alpha_name",
    "alpha_version",
    "trade_date",
    "target_id",
    "risk_flag",
    "result_json",
)

STABLE_KEY_FIELDS = ("alpha_name", "alpha_version", "trade_date", "target_id")

QUERY_FILTER_WHITELIST = frozenset(
    {
        "build_id",
        "build_name",
        "result_type",
        "result_value",
        "data_version",
        "update_time",
        "alpha_name",
        "alpha_version",
        "trade_date",
        "target_id",
        "risk_flag",
    }
)

STRING_COLUMNS = frozenset(set(BUILD_COLUMNS) - {"result_value", "risk_flag"})
FLOAT_COLUMNS = frozenset({"result_value"})
BOOL_COLUMNS = frozenset({"risk_flag"})


class BuildExportError(RuntimeError):
    """Base error for BUILD persistence failures."""


class MetadataError(ValueError):
    """Raised when BUILD metadata is missing or has an invalid type."""


class ParquetUnavailable(BuildExportError):
    """Raised only when pandas or a supported Parquet engine is unavailable."""


def _pandas():
    try:
        import pandas as pd  # type: ignore
    except (ImportError, ModuleNotFoundError) as exc:
        raise ParquetUnavailable("BUILD Parquet storage requires pandas and pyarrow or fastparquet") from exc
    return pd


def _non_empty_text(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"BUILD metadata field {field!r} must be a non-empty string")
    value = value.strip()
    if not value:
        raise MetadataError(f"BUILD metadata field {field!r} must be a non-empty string")
    return value


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"BUILD metadata field {field!r} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise MetadataError(f"BUILD metadata field {field!r} must be a finite number")
    return result


def _normalize_date(value: Any, field: str) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise MetadataError(f"BUILD metadata field {field!r} must be an ISO date")
        try:
            if "T" in text or " " in text:
                return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
            return date.fromisoformat(text).isoformat()
        except ValueError as exc:
            raise MetadataError(f"BUILD metadata field {field!r} must be an ISO date") from exc
    raise TypeError(f"BUILD metadata field {field!r} must be an ISO date")


def _normalize_timestamp(value: Any, field: str) -> str:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise MetadataError(f"BUILD metadata field {field!r} must be an ISO timestamp")
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise MetadataError(f"BUILD metadata field {field!r} must be an ISO timestamp") from exc
    else:
        raise TypeError(f"BUILD metadata field {field!r} must be an ISO timestamp")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _report_trade_date(report: Mapping[str, Any]) -> Any:
    """Find a date explicitly present in a report; never use the current date."""
    direct = ("trade_date", "data_date", "latest_data_date")
    for key in direct:
        if report.get(key) is not None:
            return report[key]
    identity = report.get("batch_identity")
    if isinstance(identity, Mapping) and identity.get("data_date") is not None:
        return identity["data_date"]
    metrics = report.get("metrics")
    if isinstance(metrics, Mapping) and metrics.get("latest_data_date") is not None:
        return metrics["latest_data_date"]
    trend = report.get("trend_report", report.get("trend"))
    if isinstance(trend, Mapping) and trend.get("latest_data_date") is not None:
        return trend["latest_data_date"]
    return None


def _stable_key_text(key: tuple[str, str, str, str]) -> str:
    return "|".join(key)


def stable_key(row: Mapping[str, Any]) -> tuple[str, str, str, str]:
    """Return the stable Alpha version/date/target key for one BUILD row."""
    values: list[str] = []
    for field in STABLE_KEY_FIELDS:
        if field not in row or row[field] is None:
            raise BuildExportError(f"BUILD row is missing stable-key field {field!r}")
        value = row[field]
        if not isinstance(value, str) or not value.strip():
            raise BuildExportError(f"BUILD stable-key field {field!r} must be a non-empty string")
        values.append(value.strip())
    return tuple(values)  # type: ignore[return-value]


def upsert_by_stable_key(
    existing_rows: Iterable[Mapping[str, Any]],
    incoming_rows: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Upsert rows by Alpha name/version/trade date/target id.

    The last incoming row wins for a key.  Sorted output makes the Parquet
    replacement reproducible while retaining every distinct Alpha version.
    """
    merged: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for source in (existing_rows, incoming_rows):
        for row in source:
            if not isinstance(row, Mapping):
                raise TypeError("BUILD rows must be mappings")
            copied = dict(row)
            merged[stable_key(copied)] = copied
    return [merged[key] for key in sorted(merged)]


# Short aliases are part of the storage surface used by the facade module.
upsert_rows = upsert_by_stable_key


def _empty_frame(pd):
    frame = pd.DataFrame({column: pd.Series(dtype="string") for column in BUILD_COLUMNS})
    frame["result_value"] = pd.Series(dtype="Float64")
    frame["risk_flag"] = pd.Series(dtype="boolean")
    return frame[list(BUILD_COLUMNS)]


def _validate_json_column(frame) -> None:
    for index, value in frame["result_json"].items():
        if value is None or (isinstance(value, float) and math.isnan(value)):
            raise BuildExportError(f"BUILD row {index} has null result_json")
        try:
            json.loads(str(value))
        except (TypeError, ValueError) as exc:
            raise BuildExportError(f"BUILD row {index} has invalid result_json") from exc


def _normalize_frame(frame):
    pd = _pandas()
    if not hasattr(frame, "columns"):
        raise TypeError("BUILD frame must be a pandas DataFrame")
    missing = [column for column in BUILD_COLUMNS if column not in frame.columns]
    if missing:
        raise BuildExportError(f"BUILD Parquet is missing required columns: {', '.join(missing)}")
    frame = frame.loc[:, list(BUILD_COLUMNS)].copy()
    for column in STRING_COLUMNS:
        frame[column] = frame[column].astype("string")
    try:
        frame["result_value"] = pd.to_numeric(frame["result_value"], errors="raise").astype("Float64")
    except (TypeError, ValueError) as exc:
        raise BuildExportError("BUILD result_value must have a fixed finite numeric type") from exc
    try:
        frame["risk_flag"] = frame["risk_flag"].astype("boolean")
    except (TypeError, ValueError) as exc:
        raise BuildExportError("BUILD risk_flag must have a fixed boolean type") from exc
    for column in BUILD_COLUMNS:
        if bool(frame[column].isna().any()):
            raise BuildExportError(f"BUILD column {column!r} contains null values")
    if bool((~frame["result_value"].map(lambda value: math.isfinite(float(value)))).any()):
        raise BuildExportError("BUILD result_value must contain only finite numbers")
    _validate_json_column(frame)
    return frame[list(BUILD_COLUMNS)]


def atomic_replace_parquet(rows_or_frame: Any, output_path: str | os.PathLike[str]) -> Path:
    """Write a fixed-schema Parquet file and replace the destination atomically."""
    pd = _pandas()
    if isinstance(rows_or_frame, pd.DataFrame):
        frame = rows_or_frame
    else:
        frame = pd.DataFrame(list(rows_or_frame), columns=list(BUILD_COLUMNS))
    frame = _normalize_frame(frame)
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".parquet", dir=destination.parent
    )
    os.close(descriptor)
    try:
        try:
            frame.to_parquet(temporary_name, index=False)
        except (ImportError, ModuleNotFoundError) as exc:
            raise ParquetUnavailable("BUILD Parquet storage requires pyarrow or fastparquet") from exc
        with open(temporary_name, "r+b") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary_name, destination)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
    return destination


# Naming variants keep the primitive discoverable without duplicating it.
replace_parquet_atomic = atomic_replace_parquet


def _read_frame(database_path: str | os.PathLike[str]):
    pd = _pandas()
    try:
        frame = pd.read_parquet(database_path)
    except (ImportError, ModuleNotFoundError) as exc:
        raise ParquetUnavailable("BUILD Parquet queries require pyarrow or fastparquet") from exc
    return _normalize_frame(frame)


def upsert_build_rows(
    database_path: str | os.PathLike[str], rows: Iterable[Mapping[str, Any]]
) -> Path:
    """Lock, read, stable-key upsert, and atomically replace a BUILD database."""
    pd = _pandas()
    destination = Path(database_path)
    lock_path = destination.with_name(f".{destination.name}.lock")
    with exclusive_lock(lock_path):
        existing = _read_frame(destination) if destination.exists() else _empty_frame(pd)
        incoming_list = [dict(row) for row in rows]
        incoming = _normalize_frame(pd.DataFrame(incoming_list, columns=list(BUILD_COLUMNS)))
        merged_rows = upsert_by_stable_key(
            existing.to_dict(orient="records"), incoming.to_dict(orient="records")
        )
        merged = pd.DataFrame(merged_rows, columns=list(BUILD_COLUMNS))
        return atomic_replace_parquet(merged, destination)


def _assert_report_identity_matches(
    report: Mapping[str, Any],
    metadata: Mapping[str, Any],
    *,
    report_field: str,
    metadata_field: str,
    normalizer,
) -> None:
    report_value = report.get(report_field)
    metadata_value = metadata.get(metadata_field)
    if report_value is None or metadata_value is None:
        return
    report_normalized = normalizer(report_value, report_field)
    metadata_normalized = normalizer(metadata_value, metadata_field)
    if report_normalized != metadata_normalized:
        raise MetadataError(
            f"report {report_field!r} conflicts with metadata {metadata_field!r}: "
            f"{report_normalized!r} != {metadata_normalized!r}"
        )


def _build_row(report: Mapping[str, Any], metadata: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(report, Mapping):
        raise TypeError("BUILD report must be a mapping")
    if not isinstance(metadata, Mapping):
        raise MetadataError("BUILD metadata must be a mapping")

    build_id = metadata.get("build_id", DEFAULT_BUILD_ID)
    build_id = _non_empty_text(build_id, "build_id")
    missing = [field for field in BUILD_REQUIRED_FIELDS if field != "build_id" and field not in metadata]
    if missing:
        raise MetadataError(
            "BUILD metadata is incomplete; missing required fields: " + ", ".join(missing)
        )

    build_name = _non_empty_text(metadata["build_name"], "build_name")
    result_type = _non_empty_text(metadata["result_type"], "result_type")
    if result_type != HEALTH_SUMMARY_RESULT_TYPE:
        raise MetadataError(
            f"BUILD result_type must be {HEALTH_SUMMARY_RESULT_TYPE!r}; "
            "this database is reserved for Alpha health summaries"
        )
    result_value = _finite_number(metadata["result_value"], "result_value")
    data_version = _non_empty_text(metadata["data_version"], "data_version")
    update_time = _normalize_timestamp(metadata["update_time"], "update_time")

    _assert_report_identity_matches(
        report, metadata, report_field="alpha_name", metadata_field="alpha_name", normalizer=_non_empty_text
    )
    _assert_report_identity_matches(
        report, metadata, report_field="version", metadata_field="alpha_version", normalizer=_non_empty_text
    )
    report_date = _report_trade_date(report)
    if report_date is not None and metadata.get("trade_date") is not None:
        if _normalize_date(report_date, "report trade_date") != _normalize_date(metadata["trade_date"], "trade_date"):
            raise MetadataError(
                "report trade date conflicts with metadata trade_date: "
                f"{_normalize_date(report_date, 'report trade_date')!r} != "
                f"{_normalize_date(metadata['trade_date'], 'trade_date')!r}"
            )

    alpha_name = metadata.get("alpha_name", report.get("alpha_name"))
    alpha_version = metadata.get("alpha_version", report.get("version"))
    trade_date = metadata.get("trade_date", _report_trade_date(report))
    target_id = metadata.get("target_id", HEALTH_SUMMARY_TARGET_ID)
    missing_row_fields = [
        field
        for field, value in (
            ("alpha_name", alpha_name),
            ("alpha_version", alpha_version),
            ("trade_date", trade_date),
            ("target_id", target_id),
        )
        if value is None
    ]
    if missing_row_fields:
        raise MetadataError(
            "BUILD metadata/report identity is incomplete; missing fields: "
            + ", ".join(missing_row_fields)
        )
    alpha_name = _non_empty_text(alpha_name, "alpha_name")
    alpha_version = _non_empty_text(alpha_version, "alpha_version")
    trade_date = _normalize_date(trade_date, "trade_date")
    target_id = _non_empty_text(target_id, "target_id")
    if target_id != HEALTH_SUMMARY_TARGET_ID:
        raise MetadataError(
            f"BUILD target_id is fixed to {HEALTH_SUMMARY_TARGET_ID!r} for one Alpha/version/date summary"
        )

    if "risk_flag" in metadata:
        risk_flag = metadata["risk_flag"]
        if not isinstance(risk_flag, bool):
            raise TypeError("BUILD metadata field 'risk_flag' must be a boolean")
    else:
        risk_flag = bool(report.get("alerts")) or report.get("health_status") not in (None, "healthy")

    raw_markers = metadata.get("source_markers", {})
    if raw_markers is None:
        raw_markers = {}
    if not isinstance(raw_markers, Mapping):
        raise TypeError("BUILD metadata field 'source_markers' must be a mapping")
    source_markers = dict(raw_markers)
    for marker in ("source_kind", "source_path", "source_id", "producer", "environment"):
        if marker in metadata:
            source_markers[marker] = metadata[marker]
    source_markers.setdefault("source_kind", "alpha_health_monitor_report")
    source_markers.setdefault("report_schema_version", report.get("schema_version"))
    source_markers.setdefault("report_checked_at", report.get("checked_at"))
    source_markers.setdefault("alpha_name", alpha_name)
    source_markers.setdefault("alpha_version", alpha_version)
    source_markers.setdefault("trade_date", trade_date)
    formal_marker = metadata.get("is_formal_production", False)
    if not isinstance(formal_marker, bool):
        raise TypeError("BUILD source marker 'is_formal_production' must be a boolean")
    source_markers.setdefault("is_formal_production", formal_marker)
    if not isinstance(source_markers["is_formal_production"], bool):
        raise TypeError("BUILD source marker 'is_formal_production' must be a boolean")
    source_markers.setdefault(
        "build_id_note",
        DEFAULT_BUILD_ID_NOTE if build_id == DEFAULT_BUILD_ID else "build id supplied by caller",
    )

    payload = {
        "report": canonicalize(dict(report)),
        "health_status": report.get("health_status"),
        "alerts": canonicalize(report.get("alerts", [])),
        "recoveries": canonicalize(report.get("recoveries", [])),
        "trend": canonicalize(report.get("trend_report", report.get("trend", {}))),
        "source_markers": canonicalize(source_markers),
    }
    try:
        result_json = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise MetadataError(f"BUILD report/metadata cannot be serialized as result_json: {exc}") from exc

    return {
        "build_id": build_id,
        "build_name": build_name,
        "result_type": result_type,
        "result_value": result_value,
        "data_version": data_version,
        "update_time": update_time,
        "alpha_name": alpha_name,
        "alpha_version": alpha_version,
        "trade_date": trade_date,
        "target_id": target_id,
        "risk_flag": risk_flag,
        "result_json": result_json,
    }


def export_build_result(
    report: Mapping[str, Any], output_path: str | os.PathLike[str], metadata: Mapping[str, Any]
) -> Path:
    """Export one complete monitor report into a local BUILD Parquet database."""
    row = _build_row(report, metadata)
    return upsert_build_rows(output_path, [row])


def _filter_value(field: str, value: Any) -> Any:
    if field == "trade_date":
        return _normalize_date(value, field)
    if field == "update_time":
        return _normalize_timestamp(value, field)
    if field == "result_value":
        return _finite_number(value, field)
    if field == "risk_flag" and not isinstance(value, bool):
        raise TypeError("BUILD query filter 'risk_flag' must be a boolean")
    if field in STRING_COLUMNS:
        return _non_empty_text(value, field)
    return value


def _plain_value(value: Any) -> Any:
    if value is None:
        return None
    try:
        if value is __import__("pandas").NA:
            return None
    except (ImportError, AttributeError):
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except ValueError:
            pass
    return value


def query_results(
    database_path: str | os.PathLike[str], filters: Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Read BUILD rows without writing, locking, network access, or monitor calls."""
    if filters is not None and not isinstance(filters, Mapping):
        raise TypeError("BUILD query filters must be a mapping or None")
    filters = dict(filters or {})
    unknown = sorted(set(filters) - QUERY_FILTER_WHITELIST)
    if unknown:
        raise ValueError("unsupported BUILD equality filter(s): " + ", ".join(unknown))
    frame = _read_frame(database_path)
    for field, raw_value in filters.items():
        value = _filter_value(field, raw_value)
        if value is None:
            frame = frame[frame[field].isna()]
        else:
            frame = frame[frame[field] == value]
    return [
        {column: _plain_value(value) for column, value in row.items()}
        for row in frame.to_dict(orient="records")
    ]


__all__ = [
    "BUILD_COLUMNS",
    "BUILD_REQUIRED_FIELDS",
    "BuildExportError",
    "DEFAULT_BUILD_ID",
    "DEFAULT_BUILD_ID_NOTE",
    "HEALTH_SUMMARY_RESULT_TYPE",
    "HEALTH_SUMMARY_TARGET_ID",
    "MetadataError",
    "ParquetUnavailable",
    "QUERY_FILTER_WHITELIST",
    "STABLE_KEY_FIELDS",
    "atomic_replace_parquet",
    "exclusive_lock",
    "export_build_result",
    "query_results",
    "replace_parquet_atomic",
    "stable_key",
    "upsert_build_rows",
    "upsert_by_stable_key",
    "upsert_rows",
]
