"""Classify market breadth states while retaining their observable evidence."""

from __future__ import annotations

import math
from collections.abc import Mapping
from numbers import Real
from typing import Any

import numpy as np
import pandas as pd

from market_breadth.errors import DataContractError
from market_breadth.indicators.arrangement import ARRANGEMENTS
from market_breadth.models import Settings
from market_breadth.state_engine.scoring import ARRANGEMENT_SCORES, heat_score

_REQUIRED_CLASSIFIER_COLUMNS = {
    "date",
    "coverage",
    "ma20_percentile",
    "ma60_percentile",
    "ma20_change_5d",
    "ma20_change_20d",
    "ma60_change_5d",
    "index_return_20d",
    "peak_decay",
    "cross_market_divergence",
    "cross_confirmation",
    "arrangement",
}
_REQUIRED_NUMERIC_COLUMNS = {
    "coverage",
    "ma20_percentile",
    "ma60_percentile",
    "ma20_change_5d",
    "ma20_change_20d",
    "ma60_change_5d",
    "index_return_20d",
    "cross_confirmation",
}
_REQUIRED_BOOLEAN_COLUMNS = {"peak_decay", "cross_market_divergence"}
_OPTIONAL_NUMERIC_COLUMNS = {
    "ma20_breadth",
    "ma60_breadth",
    "speed_percentile",
    "speed_pct",
    "ma20_change_5d_percentile",
    "breadth_change_5d_percentile",
}


def _validate_classifier_inputs(frame: pd.DataFrame) -> None:
    if not isinstance(frame, pd.DataFrame):
        raise DataContractError("classifier input must be a pandas DataFrame")
    missing = sorted(_REQUIRED_CLASSIFIER_COLUMNS.difference(frame.columns))
    if missing:
        raise DataContractError(
            "classifier frame missing required columns: " + ", ".join(missing)
        )

    invalid: list[str] = []
    for column in sorted(_REQUIRED_NUMERIC_COLUMNS | _OPTIONAL_NUMERIC_COLUMNS):
        if column not in frame.columns:
            continue
        values = frame[column]
        invalid_values = ~values.map(
            lambda value: (
                isinstance(value, Real)
                and not isinstance(value, (bool, np.bool_))
                and math.isfinite(float(value))
            )
        )
        if column not in _REQUIRED_NUMERIC_COLUMNS:
            missing = values.map(lambda value: value is None or value is pd.NA)
            invalid_values &= ~missing
        if invalid_values.any():
            invalid.append(column)
    if invalid:
        raise DataContractError(
            "classifier numeric inputs must be finite numeric values: "
            + ", ".join(invalid)
        )

    for column in sorted(_REQUIRED_BOOLEAN_COLUMNS):
        if not frame[column].map(
            lambda value: isinstance(value, (bool, np.bool_))
        ).all():
            raise DataContractError(
                f"classifier field {column} must contain non-null booleans"
            )
    if not frame["arrangement"].map(
        lambda value: isinstance(value, str) and value in ARRANGEMENTS
    ).all():
        raise DataContractError(
            "classifier arrangement must be a non-null valid arrangement"
        )


def candidate_states(row: Mapping[str, float], settings: Settings) -> list[str]:
    """Return all candidate rules matched by a row in rule priority order."""
    low = min(row["ma20_percentile"], row["ma60_percentile"]) <= settings.low_percentile
    high = min(row["ma20_percentile"], row["ma60_percentile"]) >= settings.high_percentile
    repairing = row["ma20_change_5d"] > 0 and row["ma20_change_20d"] >= 0
    diverging = row["index_return_20d"] > 0 and (
        row["ma20_change_20d"] < 0 or row["peak_decay"] or row["cross_market_divergence"]
    )
    matched: list[str] = []
    if low:
        matched.append("bottom_repair" if repairing else "oversold_ice")
    if diverging:
        matched.append("high_divergence")
    if high and row["cross_confirmation"] >= 0.6:
        matched.append("high_boil")
    if (
        row["ma20_change_5d"] > 0
        and row["ma60_change_5d"] > 0
        and row["arrangement"] == "synchronous_expansion"
    ):
        matched.append("trend_expansion")
    return matched


def _confirm_candidates(
    candidates: pd.Series, frame: pd.DataFrame, days: int
) -> pd.Series:
    """Confirm consecutive candidates independently within each scope."""
    scope = [
        column
        for column in ("universe", "rule_version", "data_version")
        if column in frame.columns
    ]
    if not scope:
        scope_groups = [(None, frame.index)]
    else:
        scope_groups = frame.groupby(scope, sort=False, dropna=False).groups.items()

    confirmed = pd.Series("state_uncertain", index=frame.index, dtype=object)
    for _, indices in scope_groups:
        scoped = candidates.loc[indices]
        same_run = scoped.groupby(scoped.ne(scoped.shift()).cumsum()).cumcount() + 1
        confirmed.loc[indices] = scoped.where(same_run.ge(days), "state_uncertain")
    return confirmed


def _quality_state(coverage: float, block: float, warn: float) -> str:
    if coverage < block:
        return "blocked"
    if coverage < warn:
        return "warning"
    return "pass"


def _value(row: Mapping[str, Any], key: str) -> Any:
    value = row.get(key, pd.NA)
    return value


def _present(value: Any) -> bool:
    return not pd.isna(value)


def _normalise_dates(frame: pd.DataFrame) -> pd.DataFrame:
    if "date" not in frame.columns:
        raise DataContractError("state frame missing required column: date")
    values = frame["date"]
    if values.map(lambda value: isinstance(value, (bool, int, float))).any():
        raise DataContractError("state date must contain valid dates")
    parsed = pd.to_datetime(values, errors="coerce", format="mixed")
    if parsed.isna().any():
        raise DataContractError("state date must contain valid dates")
    out = frame.copy()
    out["date"] = parsed.dt.strftime("%Y-%m-%d")
    scope = [
        column
        for column in ("universe", "rule_version", "data_version")
        if column in out.columns
    ]
    keys = ["date", *scope]
    if out.duplicated(keys).any():
        raise DataContractError(f"duplicate state keys: {','.join(keys)}")
    return out.sort_values(["date", *scope], kind="mergesort").reset_index(drop=True)


def _evidence(
    row: Mapping[str, Any], state: str, settings: Settings
) -> tuple[list[dict[str, Any]], float]:
    """Build auditable evidence and return its smallest threshold margin."""
    source_date = str(_value(row, "date"))
    records: list[dict[str, Any]] = []

    def add(metric: str, threshold: Any, direction: str, supporting: bool | None = None) -> None:
        value = _value(row, metric)
        if _present(value):
            if supporting is None:
                if direction in {"below_or_equal", "not_above"}:
                    supporting = value <= threshold
                elif direction == "below":
                    supporting = value < threshold
                elif direction == "above_or_equal":
                    supporting = value >= threshold
                elif direction == "above":
                    supporting = value > threshold
                elif direction == "equals":
                    supporting = value == threshold
                elif direction == "true":
                    supporting = bool(value)
                else:
                    supporting = True
            records.append(
                {
                    "metric": metric,
                    "value": value,
                    "threshold": threshold,
                    "direction": direction,
                    "source_date": source_date,
                "supporting": supporting,
                }
            )

    # Preserve the raw breadth observations that make percentile-derived rules
    # auditable, even when a row is uncertain or has conflicting matches.
    add("ma20_breadth", None, "observed")
    add("ma60_breadth", None, "observed")

    if state in {"bottom_repair", "oversold_ice"}:
        add("ma20_percentile", settings.low_percentile, "below_or_equal")
        add("ma60_percentile", settings.low_percentile, "below_or_equal")
        add("ma20_change_5d", 0.0, "above" if state == "bottom_repair" else "not_above")
        if state == "bottom_repair":
            add("ma20_change_20d", 0.0, "above_or_equal")
    elif state == "high_divergence":
        add("index_return_20d", 0.0, "above")
        add("ma20_change_20d", 0.0, "below", _value(row, "ma20_change_20d") < 0)
        add("peak_decay", True, "true", bool(_value(row, "peak_decay")))
        add(
            "cross_market_divergence",
            True,
            "true",
            bool(_value(row, "cross_market_divergence")),
        )
    elif state == "high_boil":
        add("ma20_percentile", settings.high_percentile, "above_or_equal")
        add("ma60_percentile", settings.high_percentile, "above_or_equal")
        add("cross_confirmation", 0.6, "above_or_equal")
    elif state == "trend_expansion":
        add("ma20_change_5d", 0.0, "above")
        add("ma60_change_5d", 0.0, "above")
        add("arrangement", "synchronous_expansion", "equals")

    if not records:
        return records, 0.0

    margins: list[float] = []
    for record in records:
        value = record["value"]
        threshold = record["threshold"]
        if isinstance(threshold, (int, float)) and isinstance(value, (int, float)):
            direction = record["direction"]
            if direction in {"below_or_equal", "below"}:
                distance = float(threshold) - float(value)
            elif direction in {"above_or_equal", "above"}:
                distance = float(value) - float(threshold)
            else:
                distance = 1.0 if value == threshold else 0.0
            margins.append(min(max(distance / max(abs(float(threshold)), 1.0), 0.0), 1.0))
    return records, min(margins) if margins else 1.0


def _heat_score(row: Mapping[str, Any]) -> float:
    speed = next(
        (_value(row, key) for key in (
            "speed_percentile",
            "speed_pct",
            "ma20_change_5d_percentile",
            "breadth_change_5d_percentile",
        ) if _present(_value(row, key))),
        pd.NA,
    )
    values = (
        _value(row, "ma20_percentile"),
        _value(row, "ma60_percentile"),
        speed,
        _value(row, "cross_confirmation"),
    )
    if not all(
        isinstance(value, (int, float)) and math.isfinite(float(value))
        for value in values
    ):
        return float("nan")
    arrangement_score = ARRANGEMENT_SCORES.get(str(_value(row, "arrangement")), 50.0)
    return heat_score(
        float(values[0]), float(values[1]), float(values[2]),
        arrangement_score, float(values[3]),
    )


def _confidence(row: Mapping[str, Any], evidence: list[dict[str, Any]], margin: float, settings: Settings) -> float:
    coverage = float(row["coverage"])
    coverage_component = min(coverage / settings.coverage_warn_below, 1.0)
    agreement = sum(bool(item.get("supporting")) for item in evidence) / len(evidence)
    return max(0.0, min(1.0, 0.35 * coverage_component + 0.25 * agreement + 0.20 * margin + 0.20 * float(row["cross_confirmation"])))


def classify_state(frame: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Add candidate, confirmed, quality, confidence, evidence, and warnings."""
    _validate_classifier_inputs(frame)
    out = _normalise_dates(frame)
    candidates: list[str] = []
    evidence_values: list[list[dict[str, Any]]] = []
    confidences: list[float] = []
    qualities: list[str] = []
    divergence_warnings: list[bool] = []
    peak_warnings: list[bool] = []
    conflicts: list[list[str]] = []

    for _, series in out.iterrows():
        row = series.to_dict()
        matched = candidate_states(row, settings)
        candidate = matched[0] if len(matched) == 1 else "state_uncertain"
        evidence, margin = _evidence(row, candidate, settings)
        candidates.append(candidate)
        evidence_values.append(evidence)
        coverage = float(row["coverage"])
        qualities.append(_quality_state(coverage, settings.coverage_block_below, settings.coverage_warn_below))
        divergence_warnings.append(bool(row.get("cross_market_divergence", False)))
        peak_warnings.append(bool(row.get("peak_decay", False)))
        conflicts.append(matched if len(matched) > 1 else [])
        confidences.append(
            _confidence(row, evidence, margin, settings)
            if qualities[-1] != "blocked" and len(evidence) >= 3 and candidate != "state_uncertain"
            else float("nan")
        )

    blocked = [quality == "blocked" for quality in qualities]
    confirmation_input = pd.Series(
        [
            candidate if not is_blocked else "__blocked__"
            for candidate, is_blocked in zip(candidates, blocked)
        ]
    )

    out["candidate_state"] = candidates
    out["confirmed_state"] = _confirm_candidates(
        confirmation_input, out, settings.confirm_days
    )
    out["coverage_quality"] = qualities
    out["evidence"] = evidence_values
    out["confidence"] = confidences
    out["divergence_warning"] = divergence_warnings
    out["peak_decay_warning"] = peak_warnings
    out["conflicting_rules"] = conflicts
    out["heat_score"] = [_heat_score(series.to_dict()) for _, series in out.iterrows()]
    out.loc[out["coverage_quality"] == "blocked", "confirmed_state"] = "unknown"
    return out


__all__ = ["candidate_states", "classify_state"]
