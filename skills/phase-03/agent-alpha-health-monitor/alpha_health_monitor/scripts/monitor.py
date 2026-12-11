"""Production alpha health checks with persistent alert state and audit output.

The monitor only inspects caller-provided rows. It does not calculate factors,
backtest strategies, or fetch data from PandaAI.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, pstdev
from typing import Any, Mapping

if __package__ in (None, ""):
    _ROOT = Path(__file__).resolve().parents[2]
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))

from common.canonical import append_jsonl, atomic_write_json, canonicalize, read_json, stable_hash
from common.locking import exclusive_lock
from common.timeutils import iso_utc, parse_date, parse_datetime


REQUIRED = {"alpha_name", "version", "data_date", "asset_id", "factor_value", "signal"}
OPTIONAL = {"observed_at", "produced_at", "observation_id"}
STRING_FIELDS = {"alpha_name", "version", "asset_id", "observation_id"}
DEFAULT_ACTIVE_SIGNALS = ("buy", "sell")
_LEVEL_RANK = {"info": 0, "warning": 1, "critical": 2}


class InputValidationError(ValueError):
    """Raised by strict input validation."""


class ParquetUnavailable(RuntimeError):
    """Raised when no supported Parquet writer is installed."""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _validation_issues(rows: list[Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            issues.append(
                {
                    "row_index": index,
                    "field": None,
                    "kind": "type",
                    "reason": "row must be a dictionary",
                }
            )
            continue
        for field in sorted(REQUIRED - row.keys()):
            issues.append(
                {
                    "row_index": index,
                    "field": field,
                    "kind": "missing",
                    "reason": f"required field {field!r} is missing",
                }
            )
        for field in sorted(STRING_FIELDS & row.keys()):
            value = row[field]
            if not isinstance(value, str):
                issues.append(
                    {
                        "row_index": index,
                        "field": field,
                        "kind": "type",
                        "reason": f"{field} must be a non-empty string",
                    }
                )
            elif not value.strip():
                issues.append(
                    {
                        "row_index": index,
                        "field": field,
                        "kind": "missing",
                        "reason": f"{field} must not be empty",
                    }
                )
        if "data_date" in row:
            try:
                parse_date(row["data_date"])
            except (TypeError, ValueError):
                issues.append(
                    {
                        "row_index": index,
                        "field": "data_date",
                        "kind": "type",
                        "reason": "data_date must be an ISO date or datetime",
                    }
                )
        if "factor_value" in row and not _is_number(row["factor_value"]):
            issues.append(
                {
                    "row_index": index,
                    "field": "factor_value",
                    "kind": "type",
                    "reason": "factor_value must be a finite number",
                }
            )
        if "signal" in row:
            signal = row["signal"]
            if signal is None:
                issues.append(
                    {
                        "row_index": index,
                        "field": "signal",
                        "kind": "null",
                        "reason": "signal must not be null",
                    }
                )
            elif isinstance(signal, bool) or not isinstance(signal, (str, int)):
                issues.append(
                    {
                        "row_index": index,
                        "field": "signal",
                        "kind": "type",
                        "reason": "signal must be a non-empty string or integer (bool is not allowed)",
                    }
                )
            elif isinstance(signal, str) and not signal.strip():
                issues.append(
                    {
                        "row_index": index,
                        "field": "signal",
                        "kind": "missing",
                        "reason": "signal must not be empty",
                    }
                )
        for field in ("observed_at", "produced_at"):
            if field in row:
                if row[field] is None:
                    issues.append(
                        {
                            "row_index": index,
                            "field": field,
                            "kind": "null",
                            "reason": f"{field} must not be null when present",
                        }
                    )
                else:
                    try:
                        parse_datetime(row[field])
                    except (TypeError, ValueError):
                        issues.append(
                            {
                                "row_index": index,
                                "field": field,
                                "kind": "type",
                                "reason": f"{field} must be an ISO timestamp",
                            }
                        )
    return issues


def validate_input(rows: Any, *, strict: bool = True) -> list[dict[str, Any]]:
    """Validate the row schema.

    ``strict=True`` raises on the first row-level issue. ``run`` uses the same
    validator in report mode by default so production data-quality failures can
    become alerts instead of disappearing in an exception traceback.
    """
    if not isinstance(rows, list) or not rows:
        raise InputValidationError("input_data must be a non-empty list of row dictionaries")
    issues = _validation_issues(rows)
    if strict and issues:
        issue = issues[0]
        message = f"row {issue['row_index']}"
        if issue.get("field"):
            message += f".{issue['field']}"
        message += f": {issue['reason']}"
        if issue["kind"] == "type":
            raise TypeError(message)
        raise InputValidationError(message)
    return rows


def _valid_rows(rows: list[Any], issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    invalid_indexes = {int(issue["row_index"]) for issue in issues}
    return [dict(row) for index, row in enumerate(rows) if index not in invalid_indexes and isinstance(row, Mapping)]


def _safe_text(value: Any, default: str = "unknown") -> str:
    return value.strip() if isinstance(value, str) and value.strip() else default


def _level_rank(level: Any) -> int:
    return _LEVEL_RANK.get(str(level or "warning").lower(), _LEVEL_RANK["warning"])


def _max_level(*levels: Any) -> str:
    chosen = "warning"
    for level in levels:
        if level is None:
            continue
        text = str(level)
        if _level_rank(text) > _level_rank(chosen) or (
            _level_rank(text) == _level_rank(chosen) and text == "critical"
        ):
            chosen = text
    return chosen


def _incident_key(alpha_name: str, version: str, anomaly_type: str, scope: Any) -> str:
    return stable_hash(
        {
            "kind": "incident",
            "alpha_name": alpha_name,
            "version": version,
            "anomaly_type": anomaly_type,
            "scope": scope,
        }
    )


def _record_key(alpha_name: str, version: str, data_date: str | None, anomaly_type: str, scope: Any) -> str:
    """Identify one anomaly record without making polling identity part of it."""
    return stable_hash(
        {
            "kind": "record",
            "alpha_name": alpha_name,
            "version": version,
            "data_date": data_date,
            "anomaly_type": anomaly_type,
            "scope": scope,
        }
    )


def _observation_key(
    alpha_name: str,
    version: str,
    data_date: str | None,
    anomaly_type: str,
    scope: Any,
    observation_id: str,
) -> str:
    return stable_hash(
        {
            "kind": "observation",
            "alpha_name": alpha_name,
            "version": version,
            "data_date": data_date,
            "anomaly_type": anomaly_type,
            "scope": scope,
            "observation_id": observation_id,
        }
    )


def _record_scope(record: Mapping[str, Any]) -> tuple[Any, Any, Any]:
    scope = record.get("observation_scope")
    if isinstance(scope, Mapping):
        return scope.get("alpha_name"), scope.get("version"), scope.get("data_date")
    return record.get("alpha_name"), record.get("version"), record.get("data_date")


def _duration_seconds(first_seen_at: Any, current_at: Any) -> float:
    if first_seen_at is None or current_at is None:
        return 0.0
    try:
        return max(0.0, (parse_datetime(current_at) - parse_datetime(first_seen_at)).total_seconds())
    except (TypeError, ValueError):
        return 0.0


def _load_alert_state(config: Mapping[str, Any]) -> tuple[dict[str, Any], Path | None]:
    state_path_value = config.get("state_path")
    state_path = Path(state_path_value) if state_path_value else None
    if state_path is not None:
        state = read_json(state_path, default={}) or {}
    else:
        state = config.get("alert_state", {}) or {}
    if not isinstance(state, dict):
        raise TypeError("alert state must be a JSON object")
    records = state.get("records", state.get("alerts", {}))
    if not isinstance(records, dict):
        raise TypeError("alert state records must be a JSON object")
    incidents = state.get("incidents", {})
    if not isinstance(incidents, dict):
        raise TypeError("alert state incidents must be a JSON object")
    return {"schema_version": 2, "records": records, "incidents": incidents}, state_path


class AlertLedger:
    """Keep stable anomaly records and idempotent observations across incidents."""

    def __init__(self, state: Mapping[str, Any]) -> None:
        raw_records = state.get("records", state.get("alerts", {}))
        raw_incidents = state.get("incidents", {})
        if not isinstance(raw_records, Mapping) or not isinstance(raw_incidents, Mapping):
            raise TypeError("alert state records and incidents must be JSON objects")
        self.records: dict[str, dict[str, Any]] = {
            str(key): dict(value) for key, value in raw_records.items() if isinstance(value, Mapping)
        }
        self.incidents: dict[str, dict[str, Any]] = {
            str(key): dict(value) for key, value in raw_incidents.items() if isinstance(value, Mapping)
        }
        self._backfill_legacy_state()

    def _backfill_legacy_state(self) -> None:
        """Re-key old observation-keyed records without merging dates."""
        migrated: dict[str, dict[str, Any]] = {}
        for old_key, source in self.records.items():
            record = dict(source)
            alpha_name = _safe_text(record.get("alpha_name"))
            version = _safe_text(record.get("version"))
            anomaly_type = _safe_text(record.get("anomaly_type"))
            scope = record.get("scope", "global")
            data_date = record.get("data_date")
            try:
                data_date = parse_date(data_date).isoformat() if data_date is not None else None
            except (TypeError, ValueError):
                data_date = str(data_date) if data_date is not None else None
            record_key = str(record.get("record_key") or _record_key(alpha_name, version, data_date, anomaly_type, scope))
            observation_id = _safe_text(record.get("observation_id"), f"legacy:{old_key}")
            observation_key = str(
                record.get("observation_key")
                or _observation_key(alpha_name, version, data_date, anomaly_type, scope, observation_id)
            )
            record.update(
                {
                    "alpha_name": alpha_name,
                    "version": version,
                    "data_date": data_date,
                    "record_key": record_key,
                    "observation_id": observation_id,
                    "observation_key": observation_key,
                    "dedupe_key": record_key,
                    "incident_key": str(record.get("incident_key") or _incident_key(alpha_name, version, anomaly_type, scope)),
                }
            )
            observation_ids = [str(item) for item in record.get("observation_ids", [])]
            if observation_id not in observation_ids:
                observation_ids.append(observation_id)
            record["observation_ids"] = observation_ids
            record["observation_count"] = max(int(record.get("observation_count", 0)), len(observation_ids))
            record.setdefault(
                "observation_scope",
                {"alpha_name": alpha_name, "version": version, "data_date": data_date},
            )
            existing = migrated.get(record_key)
            if existing is None:
                migrated[record_key] = record
            else:
                merged_ids = list(existing.get("observation_ids", []))
                for item in observation_ids:
                    if item not in merged_ids:
                        merged_ids.append(item)
                existing["observation_ids"] = merged_ids
                existing["observation_count"] = len(merged_ids)
                existing["occurrence_count"] = max(
                    int(existing.get("occurrence_count", 0)), int(record.get("occurrence_count", 0))
                )
                existing["consecutive_count"] = max(
                    int(existing.get("consecutive_count", 0)), int(record.get("consecutive_count", 0))
                )
                existing["alert_level"] = _max_level(existing.get("alert_level"), record.get("alert_level"))
                if record.get("last_seen_at") and str(record["last_seen_at"]) > str(existing.get("last_seen_at", "")):
                    existing["last_seen_at"] = record["last_seen_at"]
                    existing["observation_id"] = record.get("observation_id")
                    existing["observation_key"] = record.get("observation_key")
            incident_key = record["incident_key"]
            incident = self.incidents.get(incident_key)
            if incident is None:
                self.incidents[incident_key] = {
                    "incident_key": incident_key,
                    "alpha_name": alpha_name,
                    "version": version,
                    "anomaly_type": anomaly_type,
                    "scope": scope,
                    "status": record.get("status", "open"),
                    "alert_level": record.get("alert_level", "warning"),
                    "first_seen_at": record.get("first_seen_at"),
                    "last_seen_at": record.get("last_seen_at"),
                    "last_data_date": data_date,
                    "consecutive_count": int(record.get("consecutive_count", 0)),
                    "occurrence_count": int(record.get("occurrence_count", 0)),
                    "escalated": bool(record.get("escalated", False)),
                    "escalation_count": int(record.get("escalation_count", 0)),
                    "duration_seconds": float(record.get("duration_seconds", 0.0) or 0.0),
                    "observation_keys": [observation_key],
                }
            else:
                observation_keys = list(incident.get("observation_keys", []))
                if observation_key not in observation_keys:
                    observation_keys.append(observation_key)
                incident["observation_keys"] = observation_keys
                incident["alert_level"] = _max_level(incident.get("alert_level"), record.get("alert_level"))
                if data_date is not None and str(data_date) > str(incident.get("last_data_date", "")):
                    incident["last_data_date"] = data_date
        self.records = migrated

    def apply(
        self,
        candidates: Mapping[str, dict[str, Any]],
        *,
        checked_at: str,
        escalate_after: int,
        escalation_level: str,
        escalate_after_seconds: float | None = None,
        observation_scope: Mapping[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        active: list[dict[str, Any]] = []
        observed_record_keys: set[str] = set()
        observed_incidents: set[str] = set()
        for supplied_key, source_candidate in candidates.items():
            candidate = dict(source_candidate)
            alpha_name = _safe_text(candidate.get("alpha_name"))
            version = _safe_text(candidate.get("version"))
            data_date = candidate.get("data_date")
            if data_date is not None:
                try:
                    data_date = parse_date(data_date).isoformat()
                except (TypeError, ValueError):
                    data_date = str(data_date)
            anomaly_type = _safe_text(candidate.get("anomaly_type"))
            scope = candidate.get("scope", "global")
            observation_id = _safe_text(candidate.get("observation_id"), f"legacy:{supplied_key}")
            record_key = _record_key(alpha_name, version, data_date, anomaly_type, scope)
            observation_key = _observation_key(alpha_name, version, data_date, anomaly_type, scope, observation_id)
            incident_key = _incident_key(alpha_name, version, anomaly_type, scope)
            candidate.update(
                {
                    "alpha_name": alpha_name,
                    "version": version,
                    "data_date": data_date,
                    "observation_id": observation_id,
                    "observation_key": observation_key,
                    "record_key": record_key,
                    "dedupe_key": record_key,
                    "incident_key": incident_key,
                    "observation_scope": {
                        "alpha_name": alpha_name,
                        "version": version,
                        "data_date": data_date,
                    },
                }
            )
            observed_record_keys.add(record_key)
            observed_incidents.add(incident_key)
            previous_record = self.records.get(record_key)
            previous_incident = self.incidents.get(incident_key, {})
            previous_was_open = previous_incident.get("status") == "open" or (
                not previous_incident and previous_record is not None and previous_record.get("status") == "open"
            )
            previous_level = _max_level(
                previous_incident.get("alert_level") if previous_was_open else None,
                (previous_record or {}).get("alert_level") if previous_was_open else None,
                candidate.get("alert_level", "warning"),
            )
            previous_escalated = bool(
                previous_was_open
                and (previous_incident.get("escalated", False) or (previous_record or {}).get("escalated", False))
            )
            previous_observation_ids = [str(item) for item in (previous_record or {}).get("observation_ids", [])]
            if previous_record is not None and not previous_observation_ids and previous_record.get("observation_id"):
                previous_observation_ids = [str(previous_record["observation_id"])]
            is_duplicate = observation_id in previous_observation_ids
            first_seen_at = (
                previous_incident.get("first_seen_at") if previous_was_open else None
            ) or (
                previous_record.get("first_seen_at") if previous_record is not None and previous_record.get("status") == "open" else None
            ) or checked_at
            duration_seconds = _duration_seconds(first_seen_at, checked_at)
            duration_upgrade = (
                escalate_after_seconds is not None
                and duration_seconds >= float(escalate_after_seconds)
                and _level_rank(previous_level) < _level_rank(escalation_level)
            )
            if is_duplicate:
                level = previous_level
                if duration_upgrade:
                    level = _max_level(level, escalation_level)
                upgraded = previous_was_open and _level_rank(level) > _level_rank((previous_record or {}).get("alert_level"))
                observation_keys = list(previous_incident.get("observation_keys", []))
                if observation_key not in observation_keys:
                    observation_keys.append(observation_key)
                record = {
                    **(previous_record or {}),
                    **candidate,
                    "alert_level": level,
                    "status": "open",
                    "first_seen_at": first_seen_at,
                    "last_seen_at": checked_at,
                    "consecutive_count": int((previous_record or {}).get("consecutive_count", 1)),
                    "occurrence_count": int((previous_record or {}).get("occurrence_count", 1)),
                    "escalated": bool(previous_escalated or upgraded),
                    "escalation_count": int((previous_record or {}).get("escalation_count", 0)) + (1 if upgraded else 0),
                    "observation_ids": previous_observation_ids,
                    "observation_count": int((previous_record or {}).get("observation_count", len(previous_observation_ids))),
                    "duration_seconds": duration_seconds,
                }
                record.pop("resolved_at", None)
                if upgraded:
                    record["escalated_at"] = checked_at
                elif previous_was_open and previous_record and previous_record.get("escalated_at"):
                    record["escalated_at"] = previous_record["escalated_at"]
                self.records[record_key] = record
                self.incidents[incident_key] = {
                    **previous_incident,
                    "incident_key": incident_key,
                    "alpha_name": alpha_name,
                    "version": version,
                    "anomaly_type": anomaly_type,
                    "scope": scope,
                    "status": "open",
                    "alert_level": level,
                    "first_seen_at": first_seen_at,
                    "last_seen_at": checked_at,
                    "last_data_date": data_date,
                    "last_observation_id": observation_id,
                    "last_observation_key": observation_key,
                    "duration_seconds": duration_seconds,
                    "escalated": bool(previous_escalated or upgraded),
                    "escalation_count": int(previous_incident.get("escalation_count", 0)) + (1 if upgraded else 0),
                    "observation_keys": observation_keys,
                }
                if upgraded:
                    self.incidents[incident_key]["escalated_at"] = checked_at
                if not previous_was_open:
                    for lifecycle_field in ("resolved_at", "resolution_kind", "reset_at", "reset_by_data_date", "escalated_at"):
                        self.incidents[incident_key].pop(lifecycle_field, None)
                active.append(record)
                continue

            incident_observation_keys = list(previous_incident.get("observation_keys", []))
            new_incident_observation = observation_key not in incident_observation_keys
            if new_incident_observation:
                incident_observation_keys.append(observation_key)
            occurrence_count = int(previous_incident.get("occurrence_count", 0)) + (1 if new_incident_observation else 0)
            consecutive_count = int(previous_incident.get("consecutive_count", 0)) + 1 if previous_was_open else 1
            level = previous_level
            count_upgrade = consecutive_count >= max(1, int(escalate_after)) and _level_rank(level) < _level_rank(escalation_level)
            if count_upgrade or duration_upgrade:
                level = _max_level(level, escalation_level)
            escalated = bool(
                previous_escalated
                or (
                    previous_was_open
                    and previous_incident.get("alert_level") is not None
                    and _level_rank(level) > _level_rank(previous_incident.get("alert_level"))
                )
                or count_upgrade
                or duration_upgrade
            )
            escalation_count = int(previous_incident.get("escalation_count", 0)) + (1 if escalated and not previous_escalated else 0)
            first_seen_at = previous_incident.get("first_seen_at") if previous_was_open else checked_at
            duration_seconds = _duration_seconds(first_seen_at, checked_at)
            observation_ids = list(previous_observation_ids)
            if observation_id not in observation_ids:
                observation_ids.append(observation_id)
            record = {
                **candidate,
                "alert_level": level,
                "status": "open",
                "first_seen_at": first_seen_at,
                "last_seen_at": checked_at,
                "consecutive_count": consecutive_count,
                "occurrence_count": occurrence_count,
                "escalated": escalated,
                "escalation_count": escalation_count,
                "incident_consecutive_count": consecutive_count,
                "incident_occurrence_count": occurrence_count,
                "observation_ids": observation_ids,
                "observation_count": len(observation_ids),
                "duration_seconds": duration_seconds,
            }
            if escalated:
                record["escalated_at"] = checked_at
            elif previous_was_open and previous_incident.get("escalated_at"):
                record["escalated_at"] = previous_incident["escalated_at"]
            self.records[record_key] = record
            incident = {
                **previous_incident,
                "incident_key": incident_key,
                "alpha_name": alpha_name,
                "version": version,
                "anomaly_type": anomaly_type,
                "scope": scope,
                "status": "open",
                "alert_level": level,
                "first_seen_at": first_seen_at,
                "last_seen_at": checked_at,
                "last_data_date": data_date,
                "last_observation_id": observation_id,
                "last_observation_key": observation_key,
                "consecutive_count": consecutive_count,
                "occurrence_count": occurrence_count,
                "escalated": escalated,
                "escalation_count": escalation_count,
                "duration_seconds": duration_seconds,
                "observation_keys": incident_observation_keys,
            }
            if escalated:
                incident["escalated_at"] = checked_at
            elif previous_was_open and previous_incident.get("escalated_at"):
                incident["escalated_at"] = previous_incident["escalated_at"]
            if not previous_was_open:
                for lifecycle_field in ("resolved_at", "resolution_kind", "reset_at", "reset_by_data_date", "escalated_at"):
                    incident.pop(lifecycle_field, None)
            self.incidents[incident_key] = incident
            active.append(record)

        recoveries: list[dict[str, Any]] = []
        current_scope = None
        if isinstance(observation_scope, Mapping):
            current_scope = (
                observation_scope.get("alpha_name"),
                observation_scope.get("version"),
                observation_scope.get("data_date"),
            )
        if current_scope is not None:
            for record_key, previous in list(self.records.items()):
                if previous.get("status") != "open" or record_key in observed_record_keys:
                    continue
                if _record_scope(previous) != current_scope:
                    continue
                incident_key = str(previous.get("incident_key", ""))
                if incident_key in observed_incidents:
                    continue
                recovery = {
                    **previous,
                    "status": "recovered",
                    "resolved_at": checked_at,
                    "recovery_reason": "anomaly was not observed for the checked alpha/version/date",
                    "duration_seconds": _duration_seconds(previous.get("first_seen_at"), checked_at),
                }
                self.records[record_key] = recovery
                recoveries.append(recovery)
                incident = self.incidents.get(incident_key)
                if incident is not None:
                    self.incidents[incident_key] = {
                        **incident,
                        "status": "recovered",
                        "resolved_at": checked_at,
                        "duration_seconds": _duration_seconds(incident.get("first_seen_at"), checked_at),
                        "recovery_count": int(incident.get("recovery_count", 0)) + 1,
                    }

            # A newer healthy data date resets the incident streak. The old
            # record remains historical and is deliberately not a recovery.
            try:
                current_date = parse_date(current_scope[2]) if current_scope[2] is not None else None
            except (TypeError, ValueError):
                current_date = None
            if current_date is not None:
                for incident_key, incident in list(self.incidents.items()):
                    if incident.get("status") != "open" or incident_key in observed_incidents:
                        continue
                    if (incident.get("alpha_name"), incident.get("version")) != current_scope[:2]:
                        continue
                    try:
                        last_date = parse_date(incident.get("last_data_date")) if incident.get("last_data_date") is not None else None
                    except (TypeError, ValueError):
                        last_date = None
                    if last_date is None or current_date <= last_date:
                        continue
                    for record_key, record in list(self.records.items()):
                        if record.get("incident_key") != incident_key or record.get("status") != "open":
                            continue
                        self.records[record_key] = {
                            **record,
                            "status": "superseded",
                            "superseded_at": checked_at,
                            "superseded_by_data_date": current_scope[2],
                            "duration_seconds": _duration_seconds(record.get("first_seen_at"), checked_at),
                        }
                    self.incidents[incident_key] = {
                        **incident,
                        "status": "reset",
                        "resolved_at": checked_at,
                        "resolution_kind": "newer_data_date_reset",
                        "reset_at": checked_at,
                        "reset_by_data_date": current_scope[2],
                        "consecutive_count": 0,
                        "duration_seconds": _duration_seconds(incident.get("first_seen_at"), checked_at),
                    }
        return active, recoveries

    def snapshot(self, *, updated_at: str) -> dict[str, Any]:
        return {
            "schema_version": 2,
            "updated_at": updated_at,
            "records": self.records,
            "incidents": self.incidents,
        }


def _candidate(
    *,
    alpha_name: str,
    version: str,
    data_date: str | None,
    anomaly_type: str,
    reason: str,
    baseline: Any,
    current: Any,
    level: str = "warning",
    suggestion: str = "人工复核",
    scope: Any = "global",
    affected_count: int = 1,
    sample_rows: list[int] | None = None,
    observation_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    normalized_date = parse_date(data_date).isoformat() if data_date is not None else None
    normalized_observation_id = str(observation_id or "check")
    record_key = _record_key(alpha_name, version, normalized_date, anomaly_type, scope)
    incident_key = _incident_key(alpha_name, version, anomaly_type, scope)
    observation_key = _observation_key(
        alpha_name,
        version,
        normalized_date,
        anomaly_type,
        scope,
        normalized_observation_id,
    )
    return record_key, {
        "alpha_name": alpha_name,
        "version": version,
        "data_date": normalized_date,
        "anomaly_type": anomaly_type,
        "trigger_reason": reason,
        "historical_baseline": baseline,
        "current_value": current,
        "alert_level": level,
        "suggestion": suggestion,
        "scope": scope,
        "affected_count": affected_count,
        "sample_rows": list(sample_rows or []),
        "observation_id": normalized_observation_id,
        "observation_key": observation_key,
        "record_key": record_key,
        "dedupe_key": record_key,
        "incident_key": incident_key,
        "observation_scope": {
            "alpha_name": alpha_name,
            "version": version,
            "data_date": normalized_date,
        },
    }


def _add_candidate(candidates: dict[str, dict[str, Any]], item: tuple[str, dict[str, Any]]) -> None:
    key, value = item
    existing = candidates.get(key)
    if existing is None:
        candidates[key] = value
        return
    existing["affected_count"] = int(existing.get("affected_count", 1)) + int(value.get("affected_count", 1))
    samples = list(existing.get("sample_rows", []))
    for row_index in value.get("sample_rows", []):
        if row_index not in samples and len(samples) < 10:
            samples.append(row_index)
    existing["sample_rows"] = samples
    existing["alert_level"] = _max_level(existing.get("alert_level"), value.get("alert_level"))
    existing["trigger_reason"] = f"{existing.get('trigger_reason', '')}; {value.get('trigger_reason', '')}".strip("; ")


def _normalize_candidates(candidates: Mapping[str, dict[str, Any]], observation_id: str) -> dict[str, dict[str, Any]]:
    """Re-key all candidates after the batch observation id is resolved."""
    normalized: dict[str, dict[str, Any]] = {}
    for value in candidates.values():
        item = dict(value)
        alpha_name = _safe_text(item.get("alpha_name"))
        version = _safe_text(item.get("version"))
        data_date = item.get("data_date")
        if data_date is not None:
            data_date = parse_date(data_date).isoformat()
        anomaly_type = _safe_text(item.get("anomaly_type"))
        scope = item.get("scope", "global")
        record_key = _record_key(alpha_name, version, data_date, anomaly_type, scope)
        observation_key = _observation_key(alpha_name, version, data_date, anomaly_type, scope, observation_id)
        item.update(
            {
                "alpha_name": alpha_name,
                "version": version,
                "data_date": data_date,
                "observation_id": observation_id,
                "observation_key": observation_key,
                "record_key": record_key,
                "dedupe_key": record_key,
                "incident_key": _incident_key(alpha_name, version, anomaly_type, scope),
                "observation_scope": {
                    "alpha_name": alpha_name,
                    "version": version,
                    "data_date": data_date,
                },
            }
        )
        normalized[record_key] = item
    return normalized


def _parse_config(config: Mapping[str, Any] | None) -> dict[str, Any]:
    if config is None:
        return {}
    if not isinstance(config, Mapping):
        raise TypeError("config must be a mapping")
    return dict(config)


def _rollback_suggestion(settings: Mapping[str, Any], base: str) -> str:
    previous_version = settings.get("previous_version")
    if previous_version is None:
        return base
    if not isinstance(previous_version, str) or not previous_version.strip():
        raise ValueError("previous_version must be a non-empty registered version string")
    return f"{base}；可人工评估回滚至已登记 previous_version={previous_version.strip()}"


def _signal_sort_key(value: Any) -> tuple[str, str]:
    return (type(value).__name__, str(value))


def _signal_set(value: Any, *, default: tuple[Any, ...] | None = None) -> set[Any]:
    if value is None:
        return set(default or ())
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple, set, frozenset)):
        raise TypeError("signal configuration must be a sequence of strings or integers")
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (str, int)) or (isinstance(item, str) and not item.strip()):
            raise TypeError("signal configuration must contain non-empty strings or integers")
    return set(value)


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("cannot calculate a quantile for empty values")
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _baseline_values(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise TypeError("baseline must be a mapping")
    result: dict[str, Any] = {}
    if isinstance(value.get("baseline"), Mapping):
        result.update(value["baseline"])
    if isinstance(value.get("statistics"), Mapping):
        result.update(value["statistics"])
    for key, item in value.items():
        if key not in {"baseline", "statistics", "metadata", "data_range", "source", "schema"}:
            result[key] = item
    if isinstance(value.get("schema"), Mapping):
        result["schema"] = value["schema"]
    return result


def _schema_fields(settings: Mapping[str, Any], baseline: Mapping[str, Any]) -> set[str] | None:
    expected = settings.get("expected_schema_fields", settings.get("schema_fields"))
    if expected is None:
        expected = settings.get("expected_columns")
    if expected is None and isinstance(settings.get("expected_schema"), Mapping):
        expected = settings["expected_schema"].get("fields")
    if expected is None and isinstance(baseline.get("schema"), Mapping):
        expected = baseline["schema"].get("fields")
    if expected is None:
        return None
    if isinstance(expected, str) or not isinstance(expected, (list, tuple, set, frozenset)):
        raise TypeError("expected schema fields must be a sequence of strings")
    if not all(isinstance(item, str) for item in expected):
        raise TypeError("expected schema fields must be a sequence of strings")
    return set(expected)


def _positive_int(value: Any, field: str, *, allow_zero: bool = False) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if parsed < 0 or (parsed == 0 and not allow_zero):
        raise ValueError(f"{field} must be {'non-negative' if allow_zero else 'positive'}")
    if isinstance(value, float) and value != parsed:
        raise ValueError(f"{field} must be an integer")
    return parsed


def _nonnegative_float(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite non-negative number")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite non-negative number") from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return parsed


def _run_impl(input_data: Any, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Run all configured production-health checks and update alert state."""
    settings = _parse_config(config)
    if not isinstance(input_data, list):
        raise InputValidationError("input_data must be a list of row dictionaries")
    empty_input = not input_data
    if empty_input and not all(
        settings.get(field) is not None for field in ("alpha_name", "version", "expected_data_date", "due_at")
    ):
        raise InputValidationError(
            "empty input requires alpha_name, version, expected_data_date, and due_at in config"
        )
    if settings.get("strict_input", False) and not empty_input:
        validate_input(input_data, strict=True)

    checked_at = iso_utc(parse_datetime(settings["checked_at"])) if settings.get("checked_at") else iso_utc()
    as_of = parse_date(settings.get("as_of", checked_at))
    expected_data_date = parse_date(settings["expected_data_date"]).isoformat() if settings.get("expected_data_date") is not None else None
    due_at = parse_datetime(settings["due_at"]) if settings.get("due_at") is not None else None
    issues = _validation_issues(input_data)
    valid_rows = _valid_rows(input_data, issues)
    first_row = next((row for row in input_data if isinstance(row, Mapping)), {})
    alpha_names = sorted({_safe_text(row.get("alpha_name")) for row in valid_rows})
    alpha_name = _safe_text(settings.get("alpha_name"), _safe_text(first_row.get("alpha_name")))
    versions = sorted({_safe_text(row.get("version")) for row in valid_rows})
    version = _safe_text(settings.get("version"), versions[0] if versions else _safe_text(first_row.get("version")))
    valid_dates = sorted({parse_date(row["data_date"]) for row in valid_rows})
    latest_date = valid_dates[-1].isoformat() if valid_dates else expected_data_date
    batch_scope_valid = len(alpha_names) <= 1 and len(versions) <= 1 and len(valid_dates) <= 1
    row_observation_ids = sorted(
        {
            str(row["observation_id"])
            for row in valid_rows
            if isinstance(row.get("observation_id"), str) and row["observation_id"].strip()
        }
    )
    if len(row_observation_ids) > 1:
        batch_scope_valid = False
    observation_id = settings.get("observation_id")
    if observation_id is None and len(row_observation_ids) == 1:
        observation_id = row_observation_ids[0]
    if observation_id is None:
        observation_id = f"check:{checked_at}"
    if not isinstance(observation_id, str) or not observation_id.strip():
        raise InputValidationError("observation_id must be a non-empty string")
    observation_id = observation_id.strip()

    candidates: dict[str, dict[str, Any]] = {}
    registered_baseline = None
    baseline_source = "inline"
    if settings.get("registry_path"):
        from alpha_health_monitor.scripts.baseline import load_baseline

        registered_baseline = load_baseline(settings["registry_path"], alpha_name, version)
        baseline = _baseline_values(registered_baseline)
        baseline_source = "registry"
    else:
        baseline = _baseline_values(settings.get("baseline", {}))
        if not baseline:
            baseline_source = "none"
    issue_groups: dict[tuple[str, str | None], list[dict[str, Any]]] = defaultdict(list)
    for issue in issues:
        issue_groups[(issue["kind"], issue.get("field"))].append(issue)
    for (kind, field), grouped in issue_groups.items():
        anomaly_type = "null_value" if kind == "null" else ("type_invalid" if kind == "type" else "completeness")
        reason = f"{len(grouped)} row(s) failed {field or 'row'} validation"
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=latest_date,
                anomaly_type=anomaly_type,
                reason=reason,
                baseline={"required_fields": sorted(REQUIRED)},
                current={"field": field, "sample_reasons": [item["reason"] for item in grouped[:3]]},
                level="critical" if field in {"alpha_name", "version", "data_date", "factor_value", "signal"} and kind in {"type", "null"} else "warning",
                suggestion="拒绝该批次并修复生产数据格式" if kind in {"type", "null"} else "补齐字段后重新发布",
                scope=f"field:{field or 'row'}",
                affected_count=len(grouped),
                sample_rows=[int(item["row_index"]) for item in grouped[:10]],
                ),
            )

    if len(alpha_names) > 1:
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=None,
                anomaly_type="mixed_alpha",
                reason="one production batch contains multiple alpha names",
                baseline={"one_alpha_per_batch": True},
                current={"alpha_names": alpha_names},
                level="critical",
                suggestion="拆分批次并核对调度参数",
                scope="batch:alpha_name",
            ),
        )
    if len(versions) > 1:
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=None,
                anomaly_type="mixed_version",
                reason="one production batch contains multiple alpha versions",
                baseline={"one_version_per_batch": True},
                current={"versions": versions},
                level="critical",
                suggestion="拆分版本批次后再进入下游计算",
                scope="batch:version",
            ),
        )
    if len(valid_dates) > 1:
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=None,
                anomaly_type="mixed_data_date",
                reason="one production batch contains multiple data dates",
                baseline={"one_data_date_per_batch": True},
                current={"data_dates": [item.isoformat() for item in valid_dates]},
                level="critical",
                suggestion="按 data_date 分批后再监控",
                scope="batch:data_date",
            ),
        )
    if len(row_observation_ids) > 1:
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=None,
                anomaly_type="mixed_observation",
                reason="one production batch contains multiple observation ids",
                baseline={"one_observation_id_per_batch": True},
                current={"observation_ids": row_observation_ids},
                level="critical",
                suggestion="按 observation_id 分批后再监控",
                scope="batch:observation_id",
            ),
        )
    if not batch_scope_valid and (len(alpha_names) > 1 or len(versions) > 1 or len(valid_dates) > 1):
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=None,
                anomaly_type="mixed_batch",
                reason="aggregate checks are refused for a mixed alpha/version/date batch",
                baseline={"one_alpha_version_date_per_batch": True},
                current={
                    "alpha_names": alpha_names,
                    "versions": versions,
                    "data_dates": [item.isoformat() for item in valid_dates],
                },
                level="critical",
                suggestion="拒绝混合批次，拆分后分别运行监控",
                scope="batch:identity",
            ),
        )

    if alpha_names and settings.get("alpha_name") is not None and alpha_names != [alpha_name]:
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=latest_date,
                anomaly_type="alpha_mismatch",
                reason="production alpha_name does not match the configured alpha",
                baseline={"alpha_name": alpha_name},
                current={"alpha_names": alpha_names},
                level="critical",
                suggestion="检查 manifest 与生产结果的 alpha 绑定",
                scope="alpha_name",
            ),
        )

    production_status = str(settings.get("production_status", "")).lower()
    if production_status in {"failed", "error", "failure"}:
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=latest_date,
                anomaly_type="production_failed",
                reason="caller production log reported a failed result",
                baseline={"production_status": "complete"},
                current={"status": production_status, "error": settings.get("production_error")},
                level="critical",
                suggestion="修复生产任务并重新发布结果",
                scope="production_status",
            ),
        )
    elif production_status in {"incomplete", "partial"}:
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=latest_date,
                anomaly_type="production_incomplete",
                reason="caller production log reported an incomplete result",
                baseline={"production_status": "complete"},
                current={"status": production_status, "error": settings.get("production_error")},
                level="critical",
                suggestion="补齐生产分区后重新发布结果",
                scope="production_status",
            ),
        )

    if latest_date is not None and batch_scope_valid:
        max_age_days = settings.get("max_age_days", 1)
        if max_age_days is not None:
            if not _is_number(max_age_days) or float(max_age_days) < 0:
                raise ValueError("max_age_days must be a non-negative number or None")
            age_days = (as_of - valid_dates[-1]).days if valid_dates else None
            if age_days is not None and age_days > float(max_age_days):
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=latest_date,
                        anomaly_type="staleness",
                        reason=f"latest data is {age_days} day(s) old, above threshold {max_age_days}",
                        baseline={"as_of": as_of.isoformat(), "max_age_days": max_age_days},
                        current={"latest_data_date": latest_date, "age_days": age_days},
                        level="critical" if age_days > float(max_age_days) * 2 + 1 else "warning",
                        suggestion=_rollback_suggestion(settings, "暂停使用并补数"),
                        scope="latest_data",
                    ),
                )
            if age_days is not None and age_days < 0:
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=latest_date,
                        anomaly_type="future_data",
                        reason="data_date is later than the monitoring as_of date",
                        baseline={"as_of": as_of.isoformat()},
                        current={"latest_data_date": latest_date, "age_days": age_days},
                        level="critical",
                        suggestion="阻断批次并检查时钟或日期字段",
                        scope="latest_data",
                    ),
                )
        if expected_data_date is not None and valid_dates:
            if latest_date != expected_data_date:
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=latest_date,
                        anomaly_type="staleness",
                        reason="latest data_date does not match the expected production date",
                        baseline={"expected_data_date": expected_data_date},
                        current={"latest_data_date": latest_date},
                        level="critical",
                        suggestion="检查上游分区和调度状态",
                        scope="expected_data_date",
                    ),
                )

    if empty_input:
        if due_at is not None and parse_datetime(checked_at) >= due_at:
            overdue_seconds = (parse_datetime(checked_at) - due_at).total_seconds()
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=expected_data_date,
                    anomaly_type="overdue",
                    reason="expected production output is missing after due_at",
                    baseline={"due_at": iso_utc(due_at)},
                    current={"checked_at": checked_at, "overdue_seconds": overdue_seconds},
                    level="critical",
                    suggestion="检查生产任务、分区和失败日志",
                    scope="production_output",
                ),
            )
        else:
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=expected_data_date,
                    anomaly_type="not_produced",
                    reason="expected production output has not been produced",
                    baseline={"due_at": iso_utc(due_at) if due_at is not None else None},
                    current={"checked_at": checked_at, "due_at": iso_utc(due_at) if due_at is not None else None},
                    level="warning",
                    suggestion="等待 due_at 或检查生产调度状态",
                    scope="production_output",
                ),
            )

    for row_index, row in enumerate(valid_rows):
        for field in ("observed_at", "produced_at"):
            if field not in row:
                continue
            timestamp = parse_datetime(row[field])
            if timestamp > parse_datetime(checked_at):
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=parse_date(row["data_date"]).isoformat(),
                        anomaly_type="future_timestamp",
                        reason=f"{field} is later than checked_at",
                        baseline={"checked_at": checked_at},
                        current={field: iso_utc(timestamp)},
                        level="critical",
                        suggestion="检查生产时钟和时间戳来源",
                        scope=f"timestamp:{field}:{row_index}",
                        sample_rows=[row_index],
                    ),
                )

    expected_assets = settings.get("expected_assets")
    if expected_assets is not None and (
        isinstance(expected_assets, (str, bytes))
        or not isinstance(expected_assets, (list, tuple, set, frozenset))
    ):
        raise TypeError("expected_assets must be a sequence")
    expected_asset_set = set(expected_assets) if expected_assets is not None and batch_scope_valid else None
    observed_assets = {row["asset_id"] for row in valid_rows}
    if expected_asset_set is not None:
        missing_assets = sorted(expected_asset_set - observed_assets)
        unexpected_assets = sorted(observed_assets - expected_asset_set)
        if missing_assets:
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=latest_date,
                    anomaly_type="completeness",
                    reason="expected assets are missing from the production batch",
                    baseline={"expected_asset_count": len(expected_asset_set)},
                    current={"missing_count": len(missing_assets), "sample_missing": missing_assets[:10]},
                    level="critical" if len(missing_assets) > max(1, len(expected_asset_set) // 10) else "warning",
                    suggestion="补齐资产后重新生成生产结果",
                    scope="expected_assets",
                    affected_count=len(missing_assets),
                ),
            )
        if unexpected_assets:
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=latest_date,
                    anomaly_type="coverage_unexpected",
                    reason="production batch contains assets outside the expected universe",
                    baseline={"expected_asset_count": len(expected_asset_set)},
                    current={"unexpected_count": len(unexpected_assets), "sample_unexpected": unexpected_assets[:10]},
                    level="warning",
                    suggestion="检查资产池版本和过滤条件",
                    scope="expected_assets",
                    affected_count=len(unexpected_assets),
                ),
            )

    universe_size = settings.get("universe_size")
    if universe_size is None and isinstance(baseline, Mapping):
        universe_size = baseline.get("universe_size")
    if not batch_scope_valid:
        denominator = None
        covered_count = None
        coverage = None
    elif expected_asset_set is not None:
        denominator = len(expected_asset_set)
        covered_count = len(observed_assets & expected_asset_set)
    else:
        denominator = int(universe_size) if universe_size else max(1, len(observed_assets))
        covered_count = len(observed_assets)
    coverage = covered_count / max(1, denominator) if denominator is not None and covered_count is not None else None
    min_coverage = settings.get("min_coverage", 0.0)
    if not _is_number(min_coverage) or not 0 <= float(min_coverage) <= 1:
        raise ValueError("min_coverage must be between 0 and 1")
    if coverage is not None and coverage < float(min_coverage):
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=latest_date,
                anomaly_type="coverage_low",
                reason=f"coverage {coverage:.4f} is below threshold {float(min_coverage):.4f}",
                baseline={"min_coverage": float(min_coverage), "denominator": denominator},
                current={"coverage": coverage, "covered_count": covered_count},
                level="critical" if coverage < float(min_coverage) / 2 else "warning",
                suggestion="暂停发布并检查资产过滤与上游分区",
                scope="coverage",
            ),
        )

    duplicate_counts = Counter(
        (
            row.get("alpha_name"),
            row.get("version"),
            parse_date(row["data_date"]).isoformat(),
            row.get("asset_id"),
        )
        for row in valid_rows
    )
    for duplicate_key, count in duplicate_counts.items():
        if count > 1:
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=duplicate_key[2],
                    anomaly_type="duplicate",
                    reason="the same alpha/version/date/asset key appears more than once",
                    baseline={"unique_key_expected": True},
                    current={"duplicate_count": count, "key": list(duplicate_key)},
                    level="critical",
                    suggestion="去重后再进入下游计算",
                    scope=f"duplicate:{duplicate_key[2]}:{duplicate_key[3]}",
                    affected_count=count,
                ),
            )

    allowed_signals = settings.get("allowed_signals")
    if allowed_signals is not None:
        allowed = _signal_set(allowed_signals)
        invalid_signals = sorted({row["signal"] for row in valid_rows if row["signal"] not in allowed}, key=_signal_sort_key)
        if invalid_signals:
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=latest_date,
                    anomaly_type="signal_invalid",
                    reason="signal values are outside the configured allow-list",
                    baseline={"allowed_signals": sorted(allowed, key=_signal_sort_key)},
                    current={"invalid_signals": invalid_signals},
                    level="warning",
                    suggestion="检查信号编码和上下游枚举约定",
                    scope="signal",
                ),
            )

    actual_schema_fields = sorted({key for row in input_data if isinstance(row, Mapping) for key in row})
    actual_schema_types = {
        field: sorted({type(row[field]).__name__ for row in input_data if isinstance(row, Mapping) and field in row and row[field] is not None})
        for field in actual_schema_fields
    }
    expected_schema = settings.get("expected_schema_fields", settings.get("schema_fields"))
    expected_schema_types = None
    if isinstance(settings.get("expected_schema"), Mapping):
        expected_schema_types = settings["expected_schema"].get("observed_types")
    if expected_schema_types is None and isinstance(baseline.get("schema"), Mapping):
        expected_schema_types = baseline["schema"].get("observed_types")
    if expected_schema is None and isinstance(baseline.get("schema"), Mapping):
        expected_schema = baseline["schema"].get("fields")
    if expected_schema is not None:
        if isinstance(expected_schema, str) or not isinstance(expected_schema, (list, tuple, set, frozenset)):
            raise TypeError("expected schema fields must be a sequence of strings")
        expected_schema_set = set(expected_schema)
        expected_type_map = {
            str(field): sorted(str(item) for item in values)
            for field, values in (expected_schema_types or {}).items()
            if isinstance(values, (list, tuple, set, frozenset))
        }
        type_changed = bool(expected_type_map) and any(
            actual_schema_types.get(field, []) != expected_types
            for field, expected_types in expected_type_map.items()
        )
        if input_data and (set(actual_schema_fields) != expected_schema_set or type_changed):
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=latest_date,
                    anomaly_type="schema_changed",
                    reason="production fields or dtypes differ from the configured or registered schema",
                    baseline={"fields": sorted(expected_schema_set), "observed_types": expected_type_map or None},
                    current={
                        "fields": actual_schema_fields,
                        "observed_types": actual_schema_types,
                        "added_fields": sorted(set(actual_schema_fields) - expected_schema_set),
                        "missing_fields": sorted(expected_schema_set - set(actual_schema_fields)),
                    },
                    level="critical",
                    suggestion="固定生产 schema 后再发布结果",
                    scope="schema",
                ),
            )
    else:
        expected_schema_set = None

    values = [float(row["factor_value"]) for row in valid_rows] if batch_scope_valid else []
    current_mean = mean(values) if values else None
    current_std = pstdev(values) if len(values) > 1 else (0.0 if values else None)
    current_quantiles = {
        str(probability): _quantile(values, probability)
        for probability in (0.05, 0.25, 0.5, 0.75, 0.95)
    } if values else {}

    baseline_mean = float(baseline["mean"]) if baseline.get("mean") is not None else None
    baseline_std = float(baseline["std"]) if baseline.get("std") is not None else None
    if values and baseline_mean is not None:
        if baseline_std is not None and baseline_std > 0:
            mean_threshold = float(settings.get("mean_z_threshold", 3.0))
            mean_z = abs(float(current_mean) - baseline_mean) / baseline_std
            if mean_z > mean_threshold:
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=latest_date,
                        anomaly_type="distribution_shift",
                        reason=f"factor mean z-score {mean_z:.4f} exceeds threshold {mean_threshold:.4f}",
                        baseline={"mean": baseline_mean, "std": baseline_std},
                        current={"mean": current_mean, "z_score": mean_z},
                        level="critical" if mean_z > mean_threshold * 2 else "warning",
                        suggestion="检查数据口径、标准化和因子版本",
                        scope="mean",
                    ),
                )
        elif abs(float(current_mean) - baseline_mean) > float(settings.get("mean_abs_threshold", 0.0)):
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=latest_date,
                    anomaly_type="distribution_shift",
                    reason="factor mean differs from a zero-variance baseline",
                    baseline={"mean": baseline_mean, "std": baseline_std or 0.0},
                    current={"mean": current_mean},
                    level="warning",
                    suggestion="检查基线是否仍然适用",
                    scope="mean",
                ),
            )

    # Standard deviation drift is independent of the mean check.
    if values and baseline_std is not None and baseline_std >= 0 and current_std is not None:
        bounds = settings.get("std_ratio_bounds", baseline.get("std_ratio_bounds"))
        if bounds is not None:
            if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
                raise ValueError("std_ratio_bounds must contain [minimum, maximum]")
            minimum_ratio, maximum_ratio = float(bounds[0]), float(bounds[1])
            if minimum_ratio < 0 or minimum_ratio > maximum_ratio:
                raise ValueError("std_ratio_bounds must be a non-negative ordered range")
            zero_baseline_nonzero_current = baseline_std == 0 and current_std > 0
            ratio_for_check = float("inf") if zero_baseline_nonzero_current else (current_std / baseline_std if baseline_std else 1.0)
            ratio = None if zero_baseline_nonzero_current else ratio_for_check
            if ratio_for_check < minimum_ratio or ratio_for_check > maximum_ratio:
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=latest_date,
                        anomaly_type="distribution_shift",
                        reason=(
                            "zero-variance baseline has a non-zero current standard deviation"
                            if zero_baseline_nonzero_current
                            else "factor standard deviation ratio is outside configured bounds"
                        ),
                        baseline={"std": baseline_std, "std_ratio_bounds": list(bounds)},
                        current={
                            "std": current_std,
                            "std_ratio": ratio,
                            "zero_baseline": baseline_std == 0,
                            "zero_baseline_nonzero_current": zero_baseline_nonzero_current,
                        },
                        level="warning",
                        suggestion="检查截面范围、缺失值和异常值处理",
                        scope="std",
                    ),
                )

    baseline_quantiles = baseline.get("quantiles")
    if values and isinstance(baseline_quantiles, Mapping):
        threshold_config = settings.get("quantile_drift_threshold", settings.get("quantile_abs_threshold"))
        epsilon = _nonnegative_float(settings.get("quantile_drift_epsilon", 1e-12), "quantile_drift_epsilon")
        if threshold_config is None and baseline_std is None:
            raise ValueError("quantile drift needs an explicit threshold when baseline.std is unavailable")
        default_threshold = max(3.0 * abs(baseline_std or 0.0), epsilon)
        for probability_key, expected_value in baseline_quantiles.items():
            probability = float(probability_key)
            current_value = _quantile(values, probability)
            if isinstance(threshold_config, Mapping):
                threshold_value = threshold_config.get(
                    probability_key,
                    threshold_config.get(str(probability), threshold_config.get("default", default_threshold)),
                )
                threshold = _nonnegative_float(threshold_value, "quantile_drift_threshold")
            elif threshold_config is None:
                threshold = default_threshold
            else:
                threshold = _nonnegative_float(threshold_config, "quantile_drift_threshold")
            drift = abs(current_value - float(expected_value))
            if drift > threshold:
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=latest_date,
                        anomaly_type="quantile_shift",
                        reason=f"factor quantile {probability_key} drift {drift:.4f} exceeds threshold {threshold:.4f}",
                        baseline={"probability": probability, "value": float(expected_value), "threshold": threshold},
                        current={"probability": probability, "value": current_value, "drift": drift},
                        level="warning",
                        suggestion="检查因子截面分布和数据口径",
                        scope=f"quantile:{probability_key}",
                    ),
                )

    signal_count = len(valid_rows)
    active_signals = _signal_set(settings.get("active_signals"), default=DEFAULT_ACTIVE_SIGNALS)
    signal_counts = dict(sorted(Counter(row["signal"] for row in valid_rows).items(), key=lambda item: _signal_sort_key(item[0])))
    active_signal_count = sum(1 for row in valid_rows if row["signal"] in active_signals)
    signal_coverage = active_signal_count / signal_count if signal_count else 0.0

    if batch_scope_valid:
        expected_row_count = settings.get("expected_row_count")
        if expected_row_count is not None and len(valid_rows) != _positive_int(expected_row_count, "expected_row_count", allow_zero=True):
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=latest_date,
                    anomaly_type="completeness",
                    reason="valid row count does not match the expected batch size",
                    baseline={"expected_row_count": int(expected_row_count)},
                    current={"row_count": len(valid_rows)},
                    level="critical",
                    suggestion="检查分区、资产池和上游任务是否完整",
                    scope="row_count",
                ),
            )
        expected_signal_count = baseline.get("signal_count")
        signal_count_tolerance = _nonnegative_float(
            settings.get("signal_count_tolerance", 0.0), "signal_count_tolerance"
        )
        if expected_signal_count is not None:
            expected_signal_count = _nonnegative_float(expected_signal_count, "baseline.signal_count")
        if expected_signal_count is not None and abs(signal_count - expected_signal_count) > signal_count_tolerance:
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=latest_date,
                    anomaly_type="signal_count_change",
                    reason="signal count differs from the historical baseline",
                    baseline={"signal_count": expected_signal_count, "tolerance": signal_count_tolerance},
                    current=signal_count,
                    level="warning",
                    suggestion="检查信号过滤和资产池变更",
                    scope="signal_count",
                ),
            )
        expected_active = settings.get("expected_active_signal_count", baseline.get("active_signal_count"))
        active_signal_count_tolerance = _nonnegative_float(
            settings.get("active_signal_count_tolerance", signal_count_tolerance), "active_signal_count_tolerance"
        )
        if expected_active is not None:
            expected_active = _nonnegative_float(expected_active, "expected_active_signal_count")
        if expected_active is not None and abs(active_signal_count - expected_active) > active_signal_count_tolerance:
            _add_candidate(
                candidates,
                _candidate(
                    alpha_name=alpha_name,
                    version=version,
                    data_date=latest_date,
                    anomaly_type="active_signal_count_change",
                    reason="active signal count differs from the configured or historical baseline",
                    baseline={
                        "active_signal_count": expected_active,
                        "tolerance": active_signal_count_tolerance,
                        "active_signals": sorted(active_signals, key=_signal_sort_key),
                    },
                    current={"active_signal_count": active_signal_count},
                    level="warning",
                    suggestion="检查 active_signals 配置和信号过滤",
                    scope="active_signal_count",
                ),
            )
        active_count_bounds = settings.get("active_signal_count_bounds", settings.get("active_signal_count_threshold"))
        if active_count_bounds is not None:
            if isinstance(active_count_bounds, Mapping):
                lower = float(active_count_bounds.get("min", active_count_bounds.get("minimum", 0)))
                upper = float(active_count_bounds.get("max", active_count_bounds.get("maximum", float("inf"))))
            elif isinstance(active_count_bounds, (list, tuple)) and len(active_count_bounds) == 2:
                lower, upper = float(active_count_bounds[0]), float(active_count_bounds[1])
            else:
                raise ValueError("active_signal_count_bounds must contain [minimum, maximum]")
            if lower < 0 or lower > upper:
                raise ValueError("active_signal_count_bounds must be a non-negative ordered range")
            if active_signal_count < lower or active_signal_count > upper:
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=latest_date,
                        anomaly_type="active_signal_count_threshold",
                        reason="active signal count is outside the configured range",
                        baseline={"bounds": [lower, upper], "active_signals": sorted(active_signals, key=_signal_sort_key)},
                        current={"active_signal_count": active_signal_count},
                        level="warning",
                        suggestion="检查 active_signals 配置和信号过滤",
                        scope="active_signal_count_threshold",
                    ),
                )
        signal_coverage_bounds = settings.get("signal_coverage_bounds", settings.get("signal_coverage_threshold"))
        if signal_coverage_bounds is not None:
            if isinstance(signal_coverage_bounds, Mapping):
                lower = float(signal_coverage_bounds.get("min", signal_coverage_bounds.get("minimum", 0.0)))
                upper = float(signal_coverage_bounds.get("max", signal_coverage_bounds.get("maximum", 1.0)))
            elif isinstance(signal_coverage_bounds, (list, tuple)) and len(signal_coverage_bounds) == 2:
                lower, upper = float(signal_coverage_bounds[0]), float(signal_coverage_bounds[1])
            else:
                raise ValueError("signal_coverage_bounds must contain [minimum, maximum]")
            if not 0 <= lower <= upper <= 1:
                raise ValueError("signal_coverage_bounds must be between 0 and 1")
            if signal_coverage < lower or signal_coverage > upper:
                _add_candidate(
                    candidates,
                    _candidate(
                        alpha_name=alpha_name,
                        version=version,
                        data_date=latest_date,
                        anomaly_type="signal_coverage_threshold",
                        reason="active signal coverage is outside the configured range",
                        baseline={"bounds": [lower, upper], "active_signals": sorted(active_signals, key=_signal_sort_key)},
                        current={"signal_coverage": signal_coverage, "active_signal_count": active_signal_count, "row_count": signal_count},
                        level="warning",
                        suggestion="检查 signal 枚举、active_signals 配置和结果完整性",
                        scope="signal_coverage",
                    ),
                )

    expected_version = settings.get("expected_version", settings.get("version"))
    expected_versions = settings.get("expected_versions", settings.get("registered_versions", {})) or {}
    version_mismatch = len(versions) > 1
    if expected_version is not None:
        version_mismatch = version_mismatch or any(item != str(expected_version) for item in versions)
    for observed_alpha in alpha_names or [alpha_name]:
        registered = expected_versions.get(observed_alpha) if isinstance(expected_versions, Mapping) else None
        if registered is not None and any(item != str(registered) for item in versions):
            version_mismatch = True
    if version_mismatch:
        expected = expected_version if expected_version is not None else expected_versions or "one consistent version"
        _add_candidate(
            candidates,
            _candidate(
                alpha_name=alpha_name,
                version=version,
                data_date=latest_date,
                anomaly_type="version_mismatch",
                reason="production version does not match the registered version",
                baseline=expected,
                current=versions,
                level="critical",
                suggestion=_rollback_suggestion(settings, "暂停使用并核对已登记版本"),
                scope="version",
            ),
        )

    candidates = _normalize_candidates(candidates, observation_id)
    state, state_path = _load_alert_state(settings)
    ledger = AlertLedger(state)
    recovery_blocking_types = {
        "type_invalid",
        "null_value",
        "completeness",
        "schema_changed",
        "duplicate",
        "signal_invalid",
        "mixed_alpha",
        "mixed_version",
        "mixed_data_date",
        "mixed_observation",
        "mixed_batch",
        "production_failed",
        "production_incomplete",
        "not_produced",
        "overdue",
    }
    recovery_allowed = bool(settings.get("checks_ran", True)) and not issues and not any(
        item.get("anomaly_type") in recovery_blocking_types for item in candidates.values()
    )
    active_alerts, recoveries = ledger.apply(
        candidates,
        checked_at=checked_at,
        escalate_after=_positive_int(settings.get("escalate_after", 3), "escalate_after"),
        escalation_level=str(settings.get("escalation_level", "critical")),
        escalate_after_seconds=(
            _nonnegative_float(settings["escalate_after_seconds"], "escalate_after_seconds")
            if settings.get("escalate_after_seconds") is not None
            else None
        ),
        observation_scope=(
            {
                "alpha_name": alpha_name,
                "version": version,
                "data_date": latest_date,
            }
            if batch_scope_valid and recovery_allowed
            else None
        ),
    )
    alert_state = ledger.snapshot(updated_at=checked_at)
    if state_path is not None:
        atomic_write_json(state_path, alert_state)

    metrics = {
        "row_count": len(input_data),
        "raw_row_count": len(input_data),
        "valid_row_count": len(valid_rows),
        "invalid_row_count": len(input_data) - len(valid_rows),
        "unique_asset_count": len(observed_assets),
        "expected_asset_count": denominator,
        "covered_asset_count": covered_count,
        "coverage": coverage,
        "factor_mean": current_mean,
        "factor_std": current_std,
        "factor_quantiles": current_quantiles,
        "signal_count": signal_count,
        "signal_row_count": signal_count,
        "signal_counts": signal_counts,
        "active_signals": sorted(active_signals, key=_signal_sort_key),
        "active_signal_count": active_signal_count,
        "signal_coverage": signal_coverage,
        "active_signal_coverage": signal_coverage,
        "data_dates": [item.isoformat() for item in valid_dates],
        "latest_data_date": latest_date,
        "expected_data_date": expected_data_date,
        "age_days": (as_of - valid_dates[-1]).days if valid_dates else None,
        "due_at": iso_utc(due_at) if due_at is not None else None,
        "overdue_seconds": max(0.0, (parse_datetime(checked_at) - due_at).total_seconds()) if due_at is not None else None,
        "duplicate_key_count": sum(1 for count in duplicate_counts.values() if count > 1),
        "validation_issue_count": len(issues),
        "schema_fields": actual_schema_fields,
        "expected_schema_fields": sorted(expected_schema_set) if expected_schema_set is not None else None,
        "aggregate_checks_skipped": not batch_scope_valid,
        "observation_id": observation_id,
    }
    audit_log = [
        {
            "event": "monitor_started",
            "checked_at": checked_at,
            "alpha_name": alpha_name,
            "version": version,
            "expected_data_date": expected_data_date,
            "observation_id": observation_id,
            "config_fingerprint": stable_hash(settings),
            "input_row_count": len(input_data),
        },
        {
            "event": "checks_completed",
            "checked_at": checked_at,
            "checks": [
                "input_validation",
                "timeliness",
                "completeness",
                "type",
                "null",
                "schema",
                "duplicate",
                "coverage",
                "signal",
                "distribution_mean",
                "distribution_std",
                "distribution_quantile",
                "version",
            ],
            "aggregate_checks_skipped": not batch_scope_valid,
            "candidate_alert_count": len(candidates),
            "active_alert_count": len(active_alerts),
            "recovery_count": len(recoveries),
        },
    ]
    for alert in active_alerts:
        audit_log.append(
            {
                "event": "alert_opened_or_seen",
                "checked_at": checked_at,
                "dedupe_key": alert["dedupe_key"],
                "observation_id": alert.get("observation_id"),
                "incident_key": alert.get("incident_key"),
                "anomaly_type": alert["anomaly_type"],
                "alert_level": alert["alert_level"],
                "consecutive_count": alert["consecutive_count"],
                "occurrence_count": alert["occurrence_count"],
                "duration_seconds": alert.get("duration_seconds", 0.0),
                "escalated": alert["escalated"],
            }
        )
    for recovery in recoveries:
        audit_log.append(
            {
                "event": "alert_recovered",
                "checked_at": checked_at,
                "dedupe_key": recovery["dedupe_key"],
                "observation_id": recovery.get("observation_id"),
                "incident_key": recovery.get("incident_key"),
                "anomaly_type": recovery["anomaly_type"],
                "resolved_at": recovery["resolved_at"],
                "duration_seconds": recovery.get("duration_seconds", 0.0),
            }
        )
    audit_path_value = settings.get("audit_path")
    if audit_path_value:
        for event in audit_log:
            append_jsonl(audit_path_value, event)

    report = {
        "schema_version": "2.0",
        "health_status": "unhealthy" if active_alerts else "healthy",
        "batch_status": "rejected" if not batch_scope_valid else "accepted_for_checks",
        "checked_at": checked_at,
        "alpha_name": alpha_name,
        "version": version,
        "batch_identity": {
            "alpha_name": alpha_name,
            "version": version,
            "data_date": latest_date,
            "observed_alpha_names": alpha_names,
            "observed_versions": versions,
            "observed_data_dates": [item.isoformat() for item in valid_dates],
        },
        "metrics": metrics,
        "alerts": active_alerts,
        "recoveries": recoveries,
        "trend_report": {
            "baseline": dict(baseline),
            "baseline_source": baseline_source,
            "registered_baseline": registered_baseline,
            "current_mean": current_mean,
            "current_std": current_std,
            "current_quantiles": current_quantiles,
            "coverage": coverage,
            "signal_coverage": signal_coverage,
            "latest_data_date": latest_date,
            "health_history": {
                "count": len(settings["health_history"]),
                "healthy_count": sum(
                    1 for item in settings["health_history"]
                    if isinstance(item, Mapping) and item.get("health_status") == "healthy"
                ),
            } if isinstance(settings.get("health_history"), list) else None,
            "active_alert_types": sorted({alert["anomaly_type"] for alert in active_alerts}),
        },
        "audit_log": audit_log,
        "alert_state": alert_state,
    }
    return report


def _lock_path(settings: Mapping[str, Any]) -> Path | None:
    if settings.get("lock_path"):
        return Path(settings["lock_path"])
    if settings.get("state_path"):
        return Path(f"{settings['state_path']}.lock")
    if settings.get("audit_path"):
        return Path(f"{settings['audit_path']}.lock")
    return None


def run(input_data: Any, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Run checks and serialize state under the shared non-blocking writer lock."""
    settings = _parse_config(config)
    if not isinstance(input_data, list):
        raise InputValidationError("input_data must be a list of row dictionaries")
    if not input_data and not all(
        settings.get(field) is not None for field in ("alpha_name", "version", "expected_data_date", "due_at")
    ):
        raise InputValidationError(
            "input_data must be a non-empty list, or config must provide alpha_name, version, expected_data_date, and due_at"
        )
    lock_path = _lock_path(settings)
    if lock_path is None:
        return _run_impl(input_data, settings)
    with exclusive_lock(lock_path):
        return _run_impl(input_data, settings)


def write_json(report: Mapping[str, Any], path: str | Path) -> Path:
    """Write the complete monitor report as JSON."""
    return atomic_write_json(path, dict(report))


PARQUET_COLUMNS = (
    "record_type",
    "health_status",
    "batch_status",
    "checked_at",
    "alpha_name",
    "version",
    "data_date",
    "anomaly_type",
    "scope",
    "observation_id",
    "observation_key",
    "dedupe_key",
    "incident_key",
    "status",
    "alert_level",
    "trigger_reason",
    "suggestion",
    "affected_count",
    "consecutive_count",
    "occurrence_count",
    "escalation_count",
    "duration_seconds",
    "resolved_at",
    "first_seen_at",
    "last_seen_at",
    "historical_baseline_json",
    "current_value_json",
    "sample_rows_json",
    "metrics_json",
    "batch_identity_json",
)
PARQUET_INT_COLUMNS = {"affected_count", "consecutive_count", "occurrence_count", "escalation_count"}
PARQUET_FLOAT_COLUMNS = {"duration_seconds"}
PARQUET_STRING_COLUMNS = set(PARQUET_COLUMNS) - PARQUET_INT_COLUMNS - PARQUET_FLOAT_COLUMNS


def _parquet_value(value: Any) -> Any:
    if isinstance(value, (dict, list, tuple, set, frozenset)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _json_value(value: Any) -> str:
    """Store every historical/current value type in one deterministic JSON column."""
    return json.dumps(canonicalize(value), ensure_ascii=False, sort_keys=True, allow_nan=False)


def _parquet_records(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    base = {
        "health_status": report.get("health_status"),
        "batch_status": report.get("batch_status"),
        "checked_at": report.get("checked_at"),
        "alpha_name": report.get("alpha_name"),
        "version": report.get("version"),
    }
    records: list[dict[str, Any]] = []
    for record_type, source_key in (("alert", "alerts"), ("recovery", "recoveries")):
        for item in report.get(source_key, []) or []:
            row = {column: None for column in PARQUET_COLUMNS}
            row.update(base)
            row["record_type"] = record_type
            for key, value in item.items():
                if key in row:
                    row[key] = _parquet_value(value)
            if "historical_baseline" in item:
                row["historical_baseline_json"] = _json_value(item["historical_baseline"])
            if "current_value" in item:
                row["current_value_json"] = _json_value(item["current_value"])
            if "sample_rows" in item:
                row["sample_rows_json"] = _json_value(item["sample_rows"])
            records.append(row)
    summary = {column: None for column in PARQUET_COLUMNS}
    summary.update(base)
    summary["record_type"] = "summary"
    summary["metrics_json"] = json.dumps(report.get("metrics", {}), ensure_ascii=False, sort_keys=True)
    summary["batch_identity_json"] = json.dumps(report.get("batch_identity", {}), ensure_ascii=False, sort_keys=True)
    records.append(summary)
    return records


def write_parquet(report: Mapping[str, Any], path: str | Path) -> Path:
    """Write alert/recovery records to Parquet when pandas plus an engine is installed."""
    try:
        import pandas as pd  # type: ignore
    except ImportError as exc:
        raise ParquetUnavailable("Parquet output requires pandas and pyarrow or fastparquet") from exc
    try:
        frame = pd.DataFrame(_parquet_records(report), columns=list(PARQUET_COLUMNS))
        for column in PARQUET_STRING_COLUMNS:
            frame[column] = frame[column].astype("string")
        for column in PARQUET_INT_COLUMNS:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("Int64")
        for column in PARQUET_FLOAT_COLUMNS:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("Float64")
        frame.to_parquet(path, index=False)
    except (ImportError, ModuleNotFoundError, ValueError) as exc:
        raise ParquetUnavailable("Parquet output requires pandas and pyarrow or fastparquet") from exc
    return Path(path)


def read_parquet(path: str | Path) -> list[dict[str, Any]]:
    """Read a Parquet result/database through pandas and return row dictionaries."""
    try:
        import pandas as pd  # type: ignore
    except ImportError as exc:
        raise ParquetUnavailable("Parquet input requires pandas and pyarrow or fastparquet") from exc
    try:
        frame = pd.read_parquet(path)
    except (ImportError, ModuleNotFoundError, ValueError) as exc:
        raise ParquetUnavailable("Parquet input requires pandas and pyarrow or fastparquet") from exc
    return frame.to_dict(orient="records")


def write_outputs(
    report: Mapping[str, Any], *, json_path: str | Path | None = None, parquet_path: str | Path | None = None
) -> dict[str, Path]:
    result: dict[str, Path] = {}
    if json_path is not None:
        result["json"] = write_json(report, json_path)
    if parquet_path is not None:
        result["parquet"] = write_parquet(report, parquet_path)
    return result


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Check production alpha health")
    parser.add_argument("input_json", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--parquet-out", type=Path)
    parser.add_argument("--state-path", type=Path)
    args = parser.parse_args()
    with args.input_json.open("r", encoding="utf-8") as handle:
        rows = json.load(handle)
    settings = {}
    if args.config:
        with args.config.open("r", encoding="utf-8") as handle:
            settings = json.load(handle)
    if args.state_path:
        settings["state_path"] = str(args.state_path)
    report = run(rows, settings)
    if args.json_out or args.parquet_out:
        write_outputs(report, json_path=args.json_out, parquet_path=args.parquet_out)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
