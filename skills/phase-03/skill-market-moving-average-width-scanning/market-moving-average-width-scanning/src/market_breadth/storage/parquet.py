"""Atomic persistence helpers for normalized market breadth tables."""

from __future__ import annotations

import os
import re
from datetime import date as date_type
import json
import tempfile
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from market_breadth.errors import DataContractError

PRIMARY_KEYS = {
    "universe_membership": ["date", "universe", "symbol"],
    "breadth": ["date", "universe", "ma_window"],
    "derived_indicators": ["date", "universe", "ma_window"],
    "market_states": ["date", "universe", "rule_version"],
    "index_comparison": ["date", "benchmark_index"],
    "pairwise_spreads": ["date", "left_index", "right_index"],
}

CONTRACT_VERSION = "market-breadth-contract-v1"
SCHEMA_VERSION = "schema-v1"
_DATE_PARTITION = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STRING_COLUMNS = {"universe_membership": {"universe", "symbol"}, "breadth": {"universe"},
                   "derived_indicators": {"universe"}, "market_states": {"universe", "rule_version"},
                   "index_comparison": {"benchmark_index"},
                   "pairwise_spreads": {"left_index", "right_index"}}
_CANONICAL_TYPES = {
    "date": "timestamp[ns]",
    "universe": "string",
    "symbol": "string",
    "ma_window": "int64",
    "rule_version": "string",
    "benchmark_index": "string",
    "left_index": "string",
    "right_index": "string",
    "breadth": "double",
}


def _primary_key(table: str) -> list[str]:
    try:
        return PRIMARY_KEYS[table]
    except KeyError as exc:
        raise DataContractError(f"unknown table: {table}") from exc


def _normalized(frame: pd.DataFrame, table: str) -> pd.DataFrame:
    key = _primary_key(table)
    missing = [column for column in key if column not in frame.columns]
    if missing:
        raise DataContractError(f"{table} missing primary-key columns: {missing}")
    for column in _STRING_COLUMNS[table]:
        if column in frame and not (pd.api.types.is_string_dtype(frame[column]) or frame[column].dtype == object):
            raise DataContractError(f"{table} column {column} must be string-like")
    if "ma_window" in frame and not pd.api.types.is_integer_dtype(frame["ma_window"]):
        raise DataContractError(f"{table} column ma_window must be integer")
    if "date" in frame:
        parsed = pd.to_datetime(frame["date"], errors="coerce")
        if parsed.isna().any() or getattr(parsed.dt, "tz", None) is not None:
            raise DataContractError(f"{table} date column is invalid")
        frame = frame.copy()
        frame["date"] = parsed.dt.normalize().astype("datetime64[ns]")
    if frame.duplicated(key).any():
        raise DataContractError(f"duplicate primary key in {table}")
    return frame.sort_values(key, kind="mergesort").reset_index(drop=True)


def _schema_fingerprint(schema: pa.Schema) -> list[dict[str, object]]:
    return [
        {"name": field.name, "type": str(field.type), "nullable": field.nullable}
        for field in schema
    ]


def _canonical_columns(table: str) -> dict[str, str]:
    columns = {column: _CANONICAL_TYPES[column] for column in _primary_key(table)}
    if table == "breadth":
        columns["breadth"] = _CANONICAL_TYPES["breadth"]
    return columns


def _canonical_field_order(table: str) -> list[str]:
    return list(_canonical_columns(table))


def _validate_canonical_schema(schema: pa.Schema, table: str, *, check_order: bool = True) -> None:
    fields = {field.name: field for field in schema}
    expected = _canonical_columns(table)
    missing = sorted(set(expected) - set(fields))
    if missing:
        raise DataContractError(f"{table} missing canonical columns: {missing}")
    unexpected = sorted(set(fields) - set(expected))
    if unexpected:
        raise DataContractError(f"{table} has unexpected columns: {unexpected}")
    if check_order and schema.names != _canonical_field_order(table):
        raise DataContractError(
            f"{table} has invalid field order: {schema.names}; "
            f"expected {_canonical_field_order(table)}"
        )
    invalid = [
        f"{name}={fields[name].type} (expected {expected[name]})"
        for name in expected
        if str(fields[name].type) != expected[name]
    ]
    if invalid:
        raise DataContractError(f"{table} violates canonical schema: {', '.join(invalid)}")


def write_partition(frame: pd.DataFrame, root: Path, table: str, date: str) -> Path:
    normalized = _normalized(frame, table)
    if not _DATE_PARTITION.fullmatch(date):
        raise DataContractError(f"invalid partition date: {date}")
    try:
        date_type.fromisoformat(date)
    except ValueError as exc:
        raise DataContractError(f"invalid partition date: {date}") from exc
    parsed_dates = pd.to_datetime(normalized["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    if parsed_dates.ne(date).any():
        raise DataContractError(f"partition date mismatch: expected {date}")
    target = root / table / f"date={date}" / "part-0.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    temporary = Path(temporary_name)
    try:
        os.close(descriptor)
        arrow = pa.Table.from_pandas(normalized, preserve_index=False)
        _validate_canonical_schema(arrow.schema, table, check_order=False)
        normalized = normalized[_canonical_field_order(table)]
        arrow = pa.Table.from_pandas(normalized, preserve_index=False)
        _validate_canonical_schema(arrow.schema, table)
        metadata = dict(arrow.schema.metadata or {})
        metadata_schema = _schema_fingerprint(arrow.schema)
        metadata.update({
            b"market_breadth.contract_version": CONTRACT_VERSION.encode(),
            b"market_breadth.schema_version": SCHEMA_VERSION.encode(),
            b"market_breadth.table": table.encode(),
            b"market_breadth.partition_date": date.encode(),
            b"market_breadth.primary_key": json.dumps(_primary_key(table)).encode(),
            b"market_breadth.canonical_schema": json.dumps(_canonical_columns(table), sort_keys=True).encode(),
            b"market_breadth.schema": json.dumps(metadata_schema, sort_keys=True).encode(),
        })
        pq.write_table(arrow.replace_schema_metadata(metadata), temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def read_table(root: Path, table: str) -> pd.DataFrame:
    _primary_key(table)
    table_root = root / table
    for partition_root in table_root.glob("date=*"):
        if partition_root.is_dir():
            partition = partition_root.name.removeprefix("date=")
            if not _DATE_PARTITION.fullmatch(partition):
                raise DataContractError(f"invalid partition date: {partition_root}")
            try:
                date_type.fromisoformat(partition)
            except ValueError as exc:
                raise DataContractError(f"invalid partition date: {partition_root}") from exc
    paths = sorted(table_root.glob("date=*/part-*.parquet"))
    if not paths:
        return pd.DataFrame(columns=PRIMARY_KEYS[table])
    frames = []
    table_schema = None
    for path in paths:
        partition = path.parent.name.removeprefix("date=")
        if not _DATE_PARTITION.fullmatch(partition):
            raise DataContractError(f"invalid partition date: {path}")
        try:
            metadata = pq.read_schema(path).metadata or {}
            expected = {
                b"market_breadth.contract_version": CONTRACT_VERSION.encode(),
                b"market_breadth.schema_version": SCHEMA_VERSION.encode(),
                b"market_breadth.table": table.encode(),
                b"market_breadth.partition_date": partition.encode(),
            }
            if any(metadata.get(key) != value for key, value in expected.items()):
                raise DataContractError(f"invalid contract metadata: {path}")
            stored_primary_key = json.loads(metadata.get(b"market_breadth.primary_key", b"null"))
            if stored_primary_key != _primary_key(table):
                raise DataContractError(f"invalid primary-key metadata: {path}")
            actual_schema = pq.read_schema(path)
            _validate_canonical_schema(actual_schema, table)
            stored_canonical = json.loads(metadata.get(b"market_breadth.canonical_schema", b"null"))
            if stored_canonical != _canonical_columns(table):
                raise DataContractError(f"invalid canonical schema metadata: {path}")
            stored_schema = json.loads(metadata.get(b"market_breadth.schema", b"null"))
            if stored_schema != _schema_fingerprint(actual_schema):
                raise DataContractError(f"invalid schema metadata: {path}")
            current_schema = _schema_fingerprint(actual_schema)
            if table_schema is None:
                table_schema = current_schema
            elif current_schema != table_schema:
                raise DataContractError(f"inconsistent partition schema: {path}")
            frame = pd.read_parquet(path)
            parsed_dates = pd.to_datetime(frame["date"], errors="coerce").dt.strftime("%Y-%m-%d")
            if parsed_dates.isna().any() or parsed_dates.ne(partition).any():
                raise DataContractError(f"partition date mismatch: {path}")
            frames.append(frame)
        except (OSError, ValueError, KeyError) as exc:
            raise DataContractError(f"invalid parquet partition: {path}") from exc
    return _normalized(pd.concat(frames, ignore_index=True), table)


def export_csv(root: Path, table: str, path: Path) -> Path:
    frame = read_table(root, table)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        os.close(descriptor)
        frame.to_csv(temporary, index=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path
