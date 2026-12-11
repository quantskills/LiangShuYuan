"""Validated, hash-addressed and atomic publication of scan artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jsonschema import validate

from .errors import PublicationError

_REQUIRED = {"sector_summary.json", "report.md"}
_SCHEMA = Path(__file__).parents[2] / "references" / "output.schema.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _copy_artifact(value: bytes | bytearray | str | Path, destination: Path) -> None:
    if isinstance(value, (bytes, bytearray)):
        destination.write_bytes(bytes(value))
    else:
        source = Path(value)
        if not source.is_file():
            raise PublicationError(f"artifact is not a file: {source}")
        shutil.copyfile(source, destination)


def _fsync_directory(directory: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(directory, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _validate_staged(stage: Path) -> None:
    missing = _REQUIRED.difference(path.name for path in stage.iterdir())
    if missing:
        raise PublicationError(f"missing required artifacts: {', '.join(sorted(missing))}")
    try:
        summary = json.loads((stage / "sector_summary.json").read_text(encoding="utf-8"))
        schema = json.loads(_SCHEMA.read_text(encoding="utf-8"))
        validate(summary, schema)
    except Exception as exc:  # jsonschema exposes several exception classes.
        raise PublicationError(f"sector_summary.json failed validation: {exc}") from exc
    if not (stage / "report.md").read_bytes():
        raise PublicationError("report.md must not be empty")


def _manifest(stage: Path, metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    files = {
        path.name: {"sha256": _sha256(path), "bytes": path.stat().st_size}
        for path in sorted(stage.iterdir())
        if path.is_file()
    }
    result: dict[str, Any] = {
        "analysis_date": None,
        "rule_version": None,
        "data_version": None,
        "configuration_digest": None,
        "validation_status": "pass",
        "files": files,
    }
    if metadata:
        result.update(dict(metadata))
        result["validation_status"] = "pass"
        result["files"] = files
    return result


def publish_scan(
    artifacts: Mapping[str, bytes | bytearray | str | Path],
    output_root: Path,
    *,
    metadata: Mapping[str, Any] | None = None,
    archive_name: str | None = None,
) -> dict[str, Any]:
    """Validate and atomically replace ``output_root/latest``.

    If ``archive_name`` is given, also write a date-stamped copy to
    ``output_root/<archive_name>/`` so multi-day range results are preserved.
    """
    root = Path(output_root)
    root.mkdir(parents=True, exist_ok=True)
    stage_path = Path(tempfile.mkdtemp(prefix=".scan-", dir=root))
    backup = root / ".latest-backup"
    try:
        for name, value in artifacts.items():
            path = Path(name)
            if path.is_absolute() or path.name != name or name in {"MANIFEST.json", "."}:
                raise PublicationError(f"invalid artifact name: {name}")
            _copy_artifact(value, stage_path / name)
        _validate_staged(stage_path)
        manifest = _manifest(stage_path, metadata)
        (stage_path / "MANIFEST.json").write_bytes(_json_bytes(manifest) + b"\n")
        for path in stage_path.iterdir():
            with path.open("rb") as stream:
                os.fsync(stream.fileno())
        latest = root / "latest"
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
            if backup.exists():
                raise PublicationError("could not remove stale publication backup")
        if latest.exists():
            os.replace(latest, backup)
            _fsync_directory(root)
        try:
            os.replace(stage_path, latest)
            _fsync_directory(root)
        except Exception:
            if backup.exists():
                os.replace(backup, latest)
                _fsync_directory(root)
            raise
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        # Write date-stamped archive copy if requested
        if archive_name is not None:
            archive_dir = root / archive_name
            if archive_dir.exists():
                shutil.rmtree(archive_dir)
            shutil.copytree(latest, archive_dir)
        return manifest
    except PublicationError:
        raise
    except Exception as exc:
        raise PublicationError("atomic publication failed") from exc
    finally:
        if stage_path.exists():
            shutil.rmtree(stage_path, ignore_errors=True)
        if backup.exists() and not (root / "latest").exists():
            os.replace(backup, root / "latest")
            _fsync_directory(root)
        elif backup.exists():
            shutil.rmtree(backup, ignore_errors=True)


def validate_publication(output_root: Path) -> dict[str, Any]:
    """Validate a published manifest, schema, and every recorded hash."""
    latest = Path(output_root) / "latest"
    try:
        manifest = json.loads((latest / "MANIFEST.json").read_text(encoding="utf-8"))
        if manifest.get("validation_status") != "pass":
            raise PublicationError("manifest validation_status is not pass")
        _validate_staged(latest)
        files = manifest.get("files")
        if not isinstance(files, dict):
            raise PublicationError("manifest files must be a mapping")
        actual = {
            path.name
            for path in latest.iterdir()
            if path.is_file() and path.name != "MANIFEST.json"
        }
        if set(files) != actual:
            raise PublicationError("manifest artifact set does not match filesystem")
        for name, record in files.items():
            if not isinstance(name, str) or Path(name).name != name or Path(name).is_absolute():
                raise PublicationError(f"manifest contains an unsafe artifact name: {name}")
            if (
                not isinstance(record, dict)
                or not isinstance(record.get("sha256"), str)
                or not isinstance(record.get("bytes"), int)
            ):
                raise PublicationError(f"manifest record is invalid: {name}")
            path = latest / name
            if not path.is_file():
                raise PublicationError(f"manifest artifact is missing: {name}")
            if path.stat().st_size != record["bytes"]:
                raise PublicationError(f"manifest byte size mismatch: {name}")
            if _sha256(path) != record["sha256"]:
                raise PublicationError(f"hash mismatch: {name}")
        return manifest
    except PublicationError:
        raise
    except Exception as exc:
        raise PublicationError("published output is invalid") from exc
