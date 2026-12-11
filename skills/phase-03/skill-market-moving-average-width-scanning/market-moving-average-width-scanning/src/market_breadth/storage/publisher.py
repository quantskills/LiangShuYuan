"""Validated, lock-protected publication of a complete daily result."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from datetime import datetime, timezone

import jsonschema
import pandas as pd
import pyarrow as pa

from market_breadth.errors import DataContractError, PublicationError
from market_breadth.pipeline.common import PipelineResult
from market_breadth.reporting import render_markdown
from market_breadth.storage.json_output import SCHEMA_PATH, write_daily_payload
from market_breadth.storage.parquet import PRIMARY_KEYS, _normalized


HISTORY_FILES = tuple(f"{name}.parquet" for name in PRIMARY_KEYS)
LATEST_FILES = ("market_state.json", "report.md", "quality.json")
PUBLICATION_TARGETS = ("latest", "history", "MANIFEST.json")
OUTPUT_ARTIFACTS = {
    "all": ("latest/market_state.json", "latest/report.md", "latest/quality.json", *[f"history/{name}" for name in HISTORY_FILES]),
    "json": ("latest/market_state.json", "latest/quality.json"),
    "markdown": ("latest/report.md",),
    "parquet": tuple(f"history/{name}" for name in HISTORY_FILES),
    "manifest": (),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _write_json(value: object, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_json_bytes(value))


def _latest_payload(result: PipelineResult) -> dict[str, object]:
    if not result.daily_payloads:
        raise DataContractError("result has no daily payload")
    date = sorted(result.daily_payloads)[-1]
    payload = result.daily_payloads[date]
    if not isinstance(payload, dict) or payload.get("date") != date:
        raise DataContractError("daily payload date does not match its key")
    return payload


def _json_encode_container_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """JSON-encode object columns whose values are Python containers.

    History frames such as ``market_states`` (``evidence``, ``conflicting_rules``)
    and ``index_comparison`` (``structure_evidence``, ``leaders``, ``laggards``)
    carry object columns holding lists/dicts of heterogeneous scalars.  PyArrow
    cannot infer a stable struct/list type for these (e.g. an ``evidence`` list
    mixing string labels and numeric values raises "Could not convert '<label>'
    with type str: tried to convert to double"), so serialize each such column to
    a deterministic JSON string.  The value round-trips exactly on ``json.loads``
    and the encoding is applied before the schema fingerprint is computed, so the
    re-read schema check still matches.
    """
    encoded = frame
    for column in frame.columns:
        if frame[column].dtype != object:
            continue
        non_null = frame[column].dropna()
        if non_null.empty or not isinstance(non_null.iloc[0], (list, dict, tuple, set)):
            continue
        if encoded is frame:
            encoded = frame.copy()
        encoded[column] = frame[column].map(
            lambda value: None
            if value is None or (isinstance(value, float) and pd.isna(value))
            else json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        )
    return encoded


def _write_history(frame: pd.DataFrame, table: str, path: Path, data_date: str) -> None:
    normalized = _normalized(frame.copy(), table)
    if normalized.empty and table != "pairwise_spreads":
        raise DataContractError(f"{table} does not cover publication date {data_date}")
    if not normalized.empty and pd.to_datetime(normalized["date"]).dt.strftime("%Y-%m-%d").max() != data_date:
        raise DataContractError(f"{table} does not cover publication date {data_date}")
    normalized = _json_encode_container_columns(normalized)
    path.parent.mkdir(parents=True, exist_ok=True)
    expected_schema = _schema_fingerprint(normalized)
    normalized.to_parquet(path, index=False)
    reread = pd.read_parquet(path)
    if _schema_fingerprint(reread) != expected_schema:
        raise DataContractError(f"{table} re-read violates canonical schema")
    reread_normalized = _normalized(reread, table)
    if (reread_normalized.empty and table != "pairwise_spreads") or (
        not reread_normalized.empty
        and pd.to_datetime(reread_normalized["date"]).dt.strftime("%Y-%m-%d").max() != data_date
    ):
        raise DataContractError(f"re-read {table} does not cover publication date {data_date}")


def _schema_fingerprint(frame: pd.DataFrame) -> list[dict[str, object]]:
    schema = pa.Table.from_pandas(frame, preserve_index=False).schema
    return [
        {"name": field.name, "type": str(field.type), "nullable": field.nullable}
        for field in schema
    ]


def write_and_validate_stage(result: PipelineResult, stage: Path) -> None:
    payload = _latest_payload(result)
    jsonschema.validate(payload, json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    date = str(payload["date"])
    latest = stage / "latest"
    write_daily_payload(payload, json.loads(SCHEMA_PATH.read_text(encoding="utf-8")), latest / "market_state.json")
    (latest / "report.md").write_text(render_markdown(payload, allow_partial=True), encoding="utf-8")
    _write_json(payload["data_quality"], latest / "quality.json")
    frames = {
        "universe_membership": result.universe_membership,
        "breadth": result.breadth,
        "derived_indicators": result.derived_indicators,
        "market_states": result.market_states,
        "index_comparison": result.index_comparison,
        "pairwise_spreads": result.pairwise_spreads,
    }
    for table, frame in frames.items():
        _write_history(frame, table, stage / "history" / f"{table}.parquet", date)


def backup_latest(latest: Path, backup: Path) -> None:
    if backup.exists():
        shutil.rmtree(backup)
    if latest.exists():
        shutil.copytree(latest, backup)


def replace_latest_files(staged_latest: Path, latest: Path) -> None:
    if latest.exists():
        shutil.rmtree(latest)
    latest.mkdir(parents=True, exist_ok=True)
    for source in sorted(staged_latest.iterdir()):
        target = latest / source.name
        temporary = latest / f".{source.name}.publish"
        shutil.copy2(source, temporary)
        os.replace(temporary, target)


def replace_history_files(staged_history: Path, history: Path) -> None:
    if history.exists():
        shutil.rmtree(history)
    history.mkdir(parents=True, exist_ok=True)
    for source in sorted(staged_history.iterdir()):
        target = history / source.name
        temporary = history / f".{source.name}.publish"
        shutil.copy2(source, temporary)
        os.replace(temporary, target)


def restore_latest(backup: Path, latest: Path) -> None:
    if not backup.exists():
        return
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(backup, latest)


def _snapshot_publication(root: Path, backup: Path) -> None:
    if backup.exists():
        shutil.rmtree(backup)
    backup.mkdir(parents=True)
    for name in PUBLICATION_TARGETS:
        source = root / name
        if source.is_dir():
            shutil.copytree(source, backup / name)
        elif source.is_file():
            shutil.copy2(source, backup / name)


def _restore_publication(root: Path, backup: Path) -> None:
    for name in PUBLICATION_TARGETS:
        target = root / name
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
    if not backup.exists():
        return
    for source in backup.iterdir():
        target = root / source.name
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)


def write_manifest_last(
    source: Path,
    target: Path,
    *,
    source_revision: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    output_mode: str = "all",
    metadata: dict[str, object] | None = None,
) -> None:
    root = source.parent
    try:
        relative_artifacts = OUTPUT_ARTIFACTS[output_mode]
    except KeyError as exc:
        raise DataContractError(f"unsupported output mode: {output_mode}") from exc
    artifacts = [root / relative for relative in relative_artifacts]
    if not all(path.is_file() for path in artifacts):
        raise DataContractError("stage is missing expected publication files")
    state_path = root / "latest" / "market_state.json"
    if state_path.is_file():
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    elif metadata is not None:
        payload = metadata
    else:
        raise DataContractError("manifest metadata is missing without market_state.json")
    manifest = {
        "data_date": payload["date"], "generated_at": payload["generated_at"],
        "data_version": payload["data_version"], "rule_version": payload["rule_version"],
        "price_mode": payload["price_mode"], "benchmark_symbols": payload["benchmark_symbols"],
        "source_revision": source_revision or "source-v1",
        "start_date": start_date or payload["date"], "end_date": end_date or payload["date"],
        "command": "market-breadth publish", "validation_status": "pass",
        "output_mode": output_mode,
        "files": {str(path.relative_to(root)): _sha256(path) for path in artifacts},
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    temporary = Path(temporary_name)
    try:
        os.close(descriptor)
        temporary.write_bytes(_json_bytes(manifest))
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def publish_result(result: PipelineResult, production_root: Path, *, output_mode: str = "all") -> None:
    production_root.mkdir(parents=True, exist_ok=True)
    for name in ("latest", "history"):
        existing = production_root / name
        if existing.is_symlink() or existing.exists() and not existing.is_dir():
            raise PublicationError(f"{name} must be a regular directory")
    lock_path = production_root / ".publish.lock"
    with lock_path.open("a+") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        stage = Path(tempfile.mkdtemp(prefix="breadth-publish-", dir=production_root.parent))
        backup = Path(tempfile.mkdtemp(prefix="breadth-publication-backup-", dir=production_root.parent))
        shutil.rmtree(backup)
        try:
            _snapshot_publication(production_root, backup)
            write_and_validate_stage(result, stage)
            if output_mode not in OUTPUT_ARTIFACTS:
                raise DataContractError(f"unsupported output mode: {output_mode}")
            if output_mode != "all":
                keep = set(OUTPUT_ARTIFACTS[output_mode])
                for relative in OUTPUT_ARTIFACTS["all"]:
                    if relative not in keep:
                        (stage / relative).unlink(missing_ok=True)
            replace_latest_files(stage / "latest", production_root / "latest")
            replace_history_files(stage / "history", production_root / "history")
            write_manifest_last(
                stage / "MANIFEST.json", production_root / "MANIFEST.json",
                source_revision=result.source_revision,
                start_date=result.start_date,
                end_date=result.end_date,
                output_mode=output_mode,
                metadata=_latest_payload(result),
            )
        except Exception as exc:
            _restore_publication(production_root, backup)
            raise PublicationError(str(exc)) from exc
        finally:
            shutil.rmtree(stage, ignore_errors=True)
            if backup.exists():
                shutil.rmtree(backup)
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


__all__ = ["PublicationError", "publish_result", "write_and_validate_stage", "backup_latest", "replace_latest_files", "replace_history_files", "restore_latest", "write_manifest_last"]
