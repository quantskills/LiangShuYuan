"""Finite or explicitly watched polling runner for production alpha results."""

from __future__ import annotations

import argparse
import json
import math
import signal
import sys
from collections import deque
from numbers import Integral
from pathlib import Path
from threading import Event
from typing import Any, Mapping

if __package__ in (None, ""):
    _ROOT = Path(__file__).resolve().parents[2]
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))

from common.canonical import append_jsonl, atomic_write_json, read_json, stable_hash
from common.locking import exclusive_lock
from common.timeutils import iso_utc, parse_date, parse_datetime

from alpha_health_monitor.scripts.monitor import (
    InputValidationError,
    read_parquet,
    run,
    write_json,
    write_parquet,
)


DEFAULT_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "alpha_name": ("alpha_name", "factor_name"),
    "version": ("version", "data_version"),
    "data_date": ("data_date", "trade_date"),
    "asset_id": ("asset_id", "ts_code", "symbol"),
    "factor_value": ("factor_value",),
    "signal": ("signal",),
    "observed_at": ("observed_at", "update_time"),
    "produced_at": ("produced_at", "update_time"),
    "observation_id": ("observation_id", "batch_id", "run_id"),
}
OUTPUT_NAMES = {
    "state_path": "state.json",
    "audit_path": "audit.jsonl",
    "health_path": "health.json",
    "trend_path": "health_trend.json",
    "database_path": "BUILD_database.parquet",
}


class ManifestError(ValueError):
    """Raised when a caller manifest is incomplete or malformed."""


def _as_path(value: Any, base_dir: Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else base_dir / path


def load_manifest(manifest: str | Path | Mapping[str, Any]) -> dict[str, Any]:
    """Load and validate a caller JSON manifest or mapping."""
    base_dir = Path.cwd()
    if isinstance(manifest, (str, Path)):
        source = Path(manifest)
        base_dir = source.resolve().parent
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ManifestError(f"manifest not found: {source}") from exc
        except json.JSONDecodeError as exc:
            raise ManifestError(f"manifest is not valid JSON: {source}") from exc
    else:
        payload = dict(manifest) if isinstance(manifest, Mapping) else None
    if not isinstance(payload, dict):
        raise ManifestError("manifest must be a JSON object")
    for field in ("alpha_name", "version", "expected_data_date", "due_at", "input_path"):
        if field not in payload:
            raise ManifestError(f"manifest field {field!r} is required")
    for field in ("alpha_name", "version"):
        if not isinstance(payload[field], str) or not payload[field].strip():
            raise ManifestError(f"manifest {field} must be a non-empty string")
        payload[field] = payload[field].strip()
    try:
        payload["expected_data_date"] = parse_date(payload["expected_data_date"]).isoformat()
        payload["due_at"] = iso_utc(parse_datetime(payload["due_at"]))
    except (TypeError, ValueError) as exc:
        raise ManifestError("manifest expected_data_date/due_at must be valid ISO values") from exc
    config = payload.get("config", {})
    if not isinstance(config, Mapping):
        raise ManifestError("manifest config must be a JSON object")
    payload["config"] = dict(config)
    payload["_base_dir"] = str(base_dir)
    return payload


def _field_candidates(target: str, field_map: Mapping[str, Any] | None) -> tuple[str, ...]:
    if field_map is not None and target in field_map:
        value = field_map[target]
        if isinstance(value, str) and value.strip():
            return (value.strip(),)
        if isinstance(value, (list, tuple)) and all(isinstance(item, str) and item.strip() for item in value):
            return tuple(item.strip() for item in value)
        raise ManifestError(f"field_map[{target!r}] must be a source field or source-field list")
    return DEFAULT_FIELD_ALIASES.get(target, (target,))


def map_result_rows(rows: list[Mapping[str, Any]], field_map: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Normalize legacy production table names into monitor target fields."""
    if not isinstance(rows, list) or not all(isinstance(row, Mapping) for row in rows):
        raise InputValidationError("production result rows must be a list of objects")
    targets = tuple(DEFAULT_FIELD_ALIASES)
    normalized: list[dict[str, Any]] = []
    for row in rows:
        output: dict[str, Any] = {}
        mapped_source_fields: set[str] = set()
        for target in targets:
            candidates = _field_candidates(target, field_map)
            mapped_source_fields.update(candidates)
            for source in candidates:
                if source in row:
                    output[target] = row[source]
                    break
        # Retain producer extensions so schema drift remains observable. Mapped
        # source names are omitted to avoid carrying both legacy and target keys.
        for key, value in row.items():
            if key not in mapped_source_fields and key not in output:
                output[key] = value
        normalized.append(output)
    return normalized


def _read_json_payload(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    metadata: dict[str, Any] = {"production_status": "complete", "source_path": str(path)}
    if isinstance(payload, Mapping):
        metadata["production_status"] = str(payload.get("production_status", payload.get("status", "complete"))).lower()
        if payload.get("error") is not None:
            metadata["production_error"] = payload.get("error")
        if payload.get("log") is not None:
            metadata["production_log"] = payload.get("log")
        rows = payload.get("rows", payload.get("data", payload.get("results", [])))
    else:
        rows = payload
    if rows is None:
        rows = []
    if not isinstance(rows, list) or not all(isinstance(row, Mapping) for row in rows):
        raise InputValidationError("JSON production payload must contain a list of row dictionaries")
    return [dict(row) for row in rows], metadata


def read_production_input(path: str | Path | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read produced JSON/Parquet; missing/read failures become structured metadata."""
    if path is None:
        return [], {"production_status": "missing", "input_missing": True}
    source = Path(path)
    if not source.exists():
        return [], {
            "production_status": "missing",
            "input_missing": True,
            "source_path": str(source),
        }
    try:
        if source.suffix.lower() == ".parquet":
            rows = read_parquet(source)
            return rows, {"production_status": "complete", "source_path": str(source)}
        if source.suffix.lower() in {".json", ".jsonl"}:
            if source.suffix.lower() == ".jsonl":
                rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
                return [dict(row) for row in rows], {"production_status": "complete", "source_path": str(source)}
            return _read_json_payload(source)
        raise ValueError(f"unsupported production result format: {source.suffix or '<none>'}")
    except Exception as exc:  # Convert producer I/O failures to monitor input state.
        return [], {
            "production_status": "failed",
            "production_error": {"kind": type(exc).__name__, "message": str(exc)},
            "source_path": str(source),
        }


def _output_paths(manifest: Mapping[str, Any]) -> dict[str, Path]:
    base_dir = Path(str(manifest.get("_base_dir", Path.cwd())))
    config = manifest.get("config", {})
    output_dir_value = manifest.get("output_dir", config.get("output_dir")) if isinstance(config, Mapping) else manifest.get("output_dir")
    if output_dir_value is None:
        output_dir = Path(__file__).resolve().parents[1] / "runtime"
    else:
        output_dir = _as_path(output_dir_value, base_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for key, default_name in OUTPUT_NAMES.items():
        value = manifest.get(key)
        if value is None and isinstance(config, Mapping):
            value = config.get(key)
        paths[key] = _as_path(value, base_dir) if value is not None else output_dir / default_name
    paths["runner_lock_path"] = _as_path(
        manifest.get("runner_lock_path", output_dir / ".runner.lock"),
        base_dir,
    )
    return paths


def _strict_positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral):
        raise ValueError(f"{field} must be an integer")
    parsed = int(value)
    if parsed < 1:
        raise ValueError(f"{field} must be positive")
    return parsed


def _resolve_poll_seconds(manifest: Mapping[str, Any], poll_seconds: float | None, *, watch: bool) -> float:
    config = manifest.get("config", {})
    value = poll_seconds
    if value is None and isinstance(config, Mapping):
        value = config.get("poll_seconds", config.get("poll_interval_seconds"))
    if value is None:
        value = 60.0 if watch else 0.0
    if isinstance(value, bool):
        raise ValueError("poll_seconds must be a finite number")
    try:
        interval = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("poll_seconds must be a finite number") from exc
    if not math.isfinite(interval) or interval < 0 or (watch and interval <= 0):
        requirement = "greater than zero for watch" if watch else "non-negative"
        raise ValueError(f"poll_seconds must be {requirement}")
    return interval


def _trend_window(manifest: Mapping[str, Any]) -> int:
    config = manifest.get("config", {})
    value = manifest.get("trend_window")
    if value is None and isinstance(config, Mapping):
        value = config.get("trend_window", config.get("health_history_limit", 10))
    return _strict_positive_int(10 if value is None else value, "trend_window")


def _update_health_trend(report: dict[str, Any], path: Path, window: int) -> dict[str, Any]:
    existing = read_json(path, default={}) or {}
    if isinstance(existing, list):
        points = list(existing)
    elif isinstance(existing, Mapping):
        points = existing.get("points", [])
    else:
        raise ManifestError(f"health trend must be a JSON object: {path}")
    if not isinstance(points, list) or not all(isinstance(item, Mapping) for item in points):
        raise ManifestError(f"health trend points must be a list of objects: {path}")
    point = {
        "checked_at": report.get("checked_at"),
        "health_status": report.get("health_status"),
        "alpha_name": report.get("alpha_name"),
        "version": report.get("version"),
        "data_date": (report.get("metrics") or {}).get("latest_data_date"),
        "metrics": dict(report.get("metrics") or {}),
    }
    points = [dict(item) for item in points]
    points.append(point)
    points = points[-window:]
    document = {"schema_version": "1.0", "window": window, "points": points}
    atomic_write_json(path, document)
    report["health_trend"] = points
    trend_report = report.get("trend_report")
    if isinstance(trend_report, dict):
        trend_report["runner_health_history"] = {
            "count": len(points),
            "window": window,
            "points": points,
        }
    return document


def _run_once_loaded(manifest: Mapping[str, Any], *, checked_at: str | None = None) -> dict[str, Any]:
    paths = _output_paths(manifest)
    input_path_value = manifest.get("input_path")
    input_path = _as_path(input_path_value, Path(str(manifest.get("_base_dir", Path.cwd())))) if input_path_value is not None else None
    raw_rows, input_metadata = read_production_input(input_path)
    field_map = manifest.get("field_map")
    if field_map is None and isinstance(manifest.get("config"), Mapping):
        field_map = manifest["config"].get("field_map")
    if field_map is not None and not isinstance(field_map, Mapping):
        raise ManifestError("field_map must be a JSON object")
    rows = map_result_rows(raw_rows, field_map)
    status = str(input_metadata.get("production_status", "complete")).lower()
    config = dict(manifest.get("config", {}))
    config.update(
        {
            "alpha_name": manifest["alpha_name"],
            "version": manifest["version"],
            "expected_version": manifest["version"],
            "expected_data_date": manifest["expected_data_date"],
            "due_at": manifest["due_at"],
            "state_path": str(paths["state_path"]),
            "audit_path": str(paths["audit_path"]),
            "checks_ran": status in {"complete", "success", "ok"} and bool(rows),
        }
    )
    if checked_at is not None:
        config["checked_at"] = checked_at
    elif not config.get("checked_at"):
        config["checked_at"] = iso_utc()
    if status not in {"complete", "success", "ok"}:
        config["production_status"] = status
        config["production_error"] = input_metadata.get("production_error")
    report = run(rows, config)
    report["runner"] = {
        "input_path": str(input_path) if input_path is not None else None,
        "input_status": status,
        "input_metadata": input_metadata,
        "field_map": dict(field_map or {}),
        "paths": {key: str(value) for key, value in paths.items() if key != "runner_lock_path"},
    }
    _update_health_trend(report, paths["trend_path"], _trend_window(manifest))
    write_json(report, paths["health_path"])
    # This is intentionally a real Parquet write.  Missing engines propagate
    # as ParquetUnavailable instead of producing a false-success artifact.
    write_parquet(report, paths["database_path"])
    append_jsonl(
        paths["audit_path"],
        {
            "event": "runner_cycle_completed",
            "checked_at": report["checked_at"],
            "input_status": status,
            "input_path": str(input_path) if input_path is not None else None,
            "health_status": report["health_status"],
            "output_fingerprint": stable_hash(
                {"health_status": report["health_status"], "alerts": report["alerts"], "recoveries": report["recoveries"]}
            ),
        },
    )
    return report


def run_once(manifest: str | Path | Mapping[str, Any], *, checked_at: str | None = None) -> dict[str, Any]:
    """Run one manifest poll and persist stable health/state/audit/Parquet outputs."""
    normalized = load_manifest(manifest)
    paths = _output_paths(normalized)
    with exclusive_lock(paths["runner_lock_path"]):
        return _run_once_loaded(normalized, checked_at=checked_at)


def run_cycles(
    manifest: str | Path | Mapping[str, Any],
    *,
    cycles: int | None = None,
    watch: bool = False,
    poll_seconds: float | None = None,
    stop_event: Event | None = None,
    watch_history_limit: int | None = None,
) -> list[dict[str, Any]]:
    """Run finite polls or an explicit watch with bounded in-memory reports."""
    if watch and cycles is not None:
        raise ValueError("watch and cycles are mutually exclusive")
    normalized = load_manifest(manifest)
    interval = _resolve_poll_seconds(normalized, poll_seconds, watch=watch)
    if cycles is not None:
        cycle_limit = _strict_positive_int(cycles, "cycles")
    else:
        cycle_limit = None if watch else 1
    if watch:
        config = normalized.get("config", {})
        configured_limit = watch_history_limit
        if configured_limit is None and isinstance(config, Mapping):
            configured_limit = config.get("watch_history_limit", config.get("max_retained_reports", 1))
        retained_limit = _strict_positive_int(1 if configured_limit is None else configured_limit, "watch_history_limit")
        reports: deque[dict[str, Any]] = deque(maxlen=retained_limit)
    else:
        reports = []
    event = stop_event if stop_event is not None else Event()
    cycle = 0
    while not event.is_set() and (cycle_limit is None or cycle < cycle_limit):
        cycle += 1
        reports.append(run_once(manifest))
        if cycle_limit is not None and cycle >= cycle_limit:
            break
        event.wait(interval)
    return list(reports)


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Poll caller-provided production alpha results")
    parser.add_argument("manifest", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="run one poll (default)")
    mode.add_argument("--cycles", type=int, help="run a finite number of polls")
    mode.add_argument("--watch", action="store_true", help="run until SIGINT; explicit opt-in")
    parser.add_argument("--poll-seconds", type=float)
    args = parser.parse_args()
    stop_event = Event()
    previous_handler = signal.getsignal(signal.SIGINT)

    def handle_sigint(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, handle_sigint)
    try:
        if args.watch:
            reports = run_cycles(args.manifest, watch=True, poll_seconds=args.poll_seconds, stop_event=stop_event)
        else:
            reports = run_cycles(args.manifest, cycles=args.cycles or 1, poll_seconds=args.poll_seconds, stop_event=stop_event)
    finally:
        signal.signal(signal.SIGINT, previous_handler)
    print(
        json.dumps(
            [
                {
                    "cycle": index,
                    "checked_at": report["checked_at"],
                    "health_status": report["health_status"],
                    "alert_count": len(report["alerts"]),
                    "recovery_count": len(report["recoveries"]),
                }
                for index, report in enumerate(reports, start=1)
            ],
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())


__all__ = [
    "DEFAULT_FIELD_ALIASES",
    "ManifestError",
    "load_manifest",
    "map_result_rows",
    "read_production_input",
    "run_cycles",
    "run_once",
]
