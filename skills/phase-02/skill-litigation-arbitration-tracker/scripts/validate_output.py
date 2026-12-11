#!/usr/bin/env python3
"""Validate a litigation research bundle and its evidence invariants."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Iterator

try:
    from jsonschema import Draft202012Validator
except ImportError:  # pragma: no cover - dependency failure is reported explicitly
    Draft202012Validator = None  # type: ignore[assignment]

from calculate_risk_score import FACTOR_WEIGHTS, ScoreError, calculate_score


DEFAULT_SCHEMA = Path(__file__).resolve().parents[1] / "references" / "output_schema.json"


def _json_path(parts: list[Any]) -> str:
    result = "$"
    for part in parts:
        result += f"[{part}]" if isinstance(part, int) else f".{part}"
    return result


def _parse_date(value: str, path: str, errors: list[str]) -> date | None:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        errors.append(f"{path}: invalid calendar date {value!r}")
        return None


def _reference_lists(value: Any, path: list[Any] | None = None) -> Iterator[tuple[str, list[Any]]]:
    path = [] if path is None else path
    if isinstance(value, dict):
        for key, child in value.items():
            next_path = [*path, key]
            if key in {"source_ids", "evidence_source_ids", "searched_source_ids"} and isinstance(child, list):
                yield _json_path(next_path), child
            yield from _reference_lists(child, next_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _reference_lists(child, [*path, index])


def _schema_errors(bundle: dict[str, Any], schema_path: Path) -> list[str]:
    if Draft202012Validator is None:
        return ["jsonschema is required; install it before validating bundles"]
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"Unable to load schema {schema_path}: {exc}"]
    validator = Draft202012Validator(schema)
    return [
        f"{_json_path(list(error.absolute_path))}: {error.message}"
        for error in sorted(validator.iter_errors(bundle), key=lambda item: list(item.absolute_path))
    ]


def _validate_dates(bundle: dict[str, Any], errors: list[str]) -> None:
    as_of = _parse_date(bundle.get("as_of_date"), "$.as_of_date", errors)
    period = bundle.get("period", {})
    start = _parse_date(period.get("start_date"), "$.period.start_date", errors)
    end = _parse_date(period.get("end_date"), "$.period.end_date", errors)
    if start and end and start > end:
        errors.append("$.period: start_date must not be later than end_date")
    if end and as_of and end > as_of:
        errors.append("$.period.end_date must not be later than as_of_date")
    for index, entry in enumerate(bundle.get("coverage", {}).get("search_log", [])):
        checked = _parse_date(entry.get("checked_at"), f"$.coverage.search_log[{index}].checked_at", errors)
        if checked and as_of and checked > as_of:
            errors.append(f"$.coverage.search_log[{index}].checked_at must not be later than bundle as_of_date")
    for index, source in enumerate(bundle.get("sources", [])):
        published = source.get("published_date")
        accessed = _parse_date(source.get("accessed_at"), f"$.sources[{index}].accessed_at", errors)
        published_date = None if published is None else _parse_date(published, f"$.sources[{index}].published_date", errors)
        if published_date and accessed and published_date > accessed:
            errors.append(f"$.sources[{index}]: published_date must not be later than accessed_at")
        if accessed and as_of and accessed > as_of:
            errors.append(f"$.sources[{index}].accessed_at must not be later than bundle as_of_date")
    for index, case in enumerate(bundle.get("cases", [])):
        status_date = _parse_date(case.get("current_status", {}).get("as_of_date"), f"$.cases[{index}].current_status.as_of_date", errors)
        if status_date and as_of and status_date > as_of:
            errors.append(f"$.cases[{index}].current_status.as_of_date must not be later than bundle as_of_date")
        relative_value = case.get("financial_exposure", {}).get("relative_metric", {}).get("as_of_date")
        relative_date = None if relative_value is None else _parse_date(
            relative_value, f"$.cases[{index}].financial_exposure.relative_metric.as_of_date", errors
        )
        if relative_date and as_of and relative_date > as_of:
            errors.append(
                f"$.cases[{index}].financial_exposure.relative_metric.as_of_date "
                "must not be later than bundle as_of_date"
            )
        for event_index, event in enumerate(case.get("timeline", [])):
            event_value = event.get("date")
            event_date = None if event_value is None else _parse_date(
                event_value, f"$.cases[{index}].timeline[{event_index}].date", errors
            )
            if event_date and as_of and event_date > as_of and event.get("event_status") != "scheduled":
                errors.append(
                    f"$.cases[{index}].timeline[{event_index}].date may be later than bundle as_of_date only for a scheduled event"
                )


def _validate_sources(bundle: dict[str, Any], errors: list[str], warnings: list[str]) -> dict[str, dict[str, Any]]:
    sources = bundle.get("sources", [])
    source_ids = [source.get("id") for source in sources]
    duplicates = [value for value, count in Counter(source_ids).items() if count > 1]
    if duplicates:
        errors.append("Duplicate source ids: " + ", ".join(map(str, duplicates)))
    index = {source.get("id"): source for source in sources if isinstance(source.get("id"), str)}
    for path, references in _reference_lists(bundle):
        for source_id in references:
            if source_id not in index:
                errors.append(f"{path}: unknown source id {source_id!r}")
    searched = bundle.get("coverage", {}).get("searched_source_ids", [])
    if not searched:
        warnings.append("coverage.searched_source_ids is empty; completeness claims should be interpreted narrowly")
    return index


def _case_source_rules(bundle: dict[str, Any], sources: dict[str, dict[str, Any]], errors: list[str]) -> None:
    case_ids = [case.get("case_id") for case in bundle.get("cases", [])]
    duplicates = [value for value, count in Counter(case_ids).items() if count > 1]
    if duplicates:
        errors.append("Duplicate case ids: " + ", ".join(map(str, duplicates)))
    for index, case in enumerate(bundle.get("cases", [])):
        cited = [sources[source_id] for source_id in case.get("source_ids", []) if source_id in sources]
        if not any(source.get("tier") in {1, 2} and source.get("verified") is True for source in cited):
            errors.append(f"$.cases[{index}].source_ids: a case requires at least one verified Tier 1/2 source")
        if cited and all(source.get("independence") == "self-reported" for source in cited):
            if case.get("verification_status") != "partially-confirmed":
                errors.append(f"$.cases[{index}]: self-reported-only cases must be partially-confirmed")
        for path, references in _reference_lists(case, ["cases", index]):
            for source_id in references:
                if source_id in sources and sources[source_id].get("verified") is not True:
                    errors.append(f"{path}: confirmed case fields may not cite an unverified source {source_id!r}")
        required_references = [
            (f"$.cases[{index}].field_source_ids.case_title", case.get("field_source_ids", {}).get("case_title", [])),
            (f"$.cases[{index}].field_source_ids.case_type", case.get("field_source_ids", {}).get("case_type", [])),
            (f"$.cases[{index}].field_source_ids.jurisdiction", case.get("field_source_ids", {}).get("jurisdiction", [])),
            (f"$.cases[{index}].financial_exposure.source_ids", case.get("financial_exposure", {}).get("source_ids", [])),
            (f"$.cases[{index}].current_status.source_ids", case.get("current_status", {}).get("source_ids", [])),
            (
                f"$.cases[{index}].investment_impact.evidence_source_ids",
                case.get("investment_impact", {}).get("evidence_source_ids", []),
            ),
        ]
        required_references.extend(
            (f"$.cases[{index}].parties[{item_index}].source_ids", item.get("source_ids", []))
            for item_index, item in enumerate(case.get("parties", []))
        )
        if case.get("topics"):
            required_references.append(
                (f"$.cases[{index}].field_source_ids.topics", case.get("field_source_ids", {}).get("topics", []))
            )
        if case.get("forum") is not None:
            required_references.append(
                (f"$.cases[{index}].field_source_ids.forum", case.get("field_source_ids", {}).get("forum", []))
            )
        if case.get("docket_number") is not None:
            required_references.append(
                (
                    f"$.cases[{index}].field_source_ids.docket_number",
                    case.get("field_source_ids", {}).get("docket_number", []),
                )
            )
        required_references.extend(
            (f"$.cases[{index}].timeline[{item_index}].source_ids", item.get("source_ids", []))
            for item_index, item in enumerate(case.get("timeline", []))
        )
        required_references.extend(
            (f"$.cases[{index}].monitoring_items[{item_index}].source_ids", item.get("source_ids", []))
            for item_index, item in enumerate(case.get("monitoring_items", []))
        )
        for path, references in required_references:
            if not references:
                errors.append(f"{path}: at least one source id is required")

        exposure = case.get("financial_exposure", {})
        amount, currency, basis = exposure.get("amount"), exposure.get("currency"), exposure.get("basis")
        if amount is not None and (currency is None or basis == "unknown"):
            errors.append(
                f"$.cases[{index}].financial_exposure: a known amount requires currency and a non-unknown basis"
            )
        if amount is None and currency is not None:
            errors.append(f"$.cases[{index}].financial_exposure.currency: currency requires a known amount")
        relative = exposure.get("relative_metric", {})
        if relative.get("percentage") is not None:
            if relative.get("metric") is None or relative.get("as_of_date") is None or not relative.get("source_ids"):
                errors.append(
                    f"$.cases[{index}].financial_exposure.relative_metric: percentage requires metric, as_of_date and source_ids"
                )
    for index, claim in enumerate(bundle.get("unverified_claims", [])):
        cited = [sources[source_id] for source_id in claim.get("evidence_source_ids", []) if source_id in sources]
        if not cited:
            errors.append(f"$.unverified_claims[{index}]: an unverified claim requires at least one cited Tier 3/4 source")
        if cited and any(source.get("tier") in {1, 2} for source in cited):
            errors.append(f"$.unverified_claims[{index}]: unverified claims may only cite Tier 3/4 sources")


def _validate_source_classification(bundle: dict[str, Any], errors: list[str]) -> None:
    for index, source in enumerate(bundle.get("sources", [])):
        source_type, tier, independence = source.get("source_type"), source.get("tier"), source.get("independence")
        if source_type == "established-media" and tier != 3:
            errors.append(f"$.sources[{index}]: established-media must be Tier 3")
        if source_type == "established-media" and independence != "independent-secondary":
            errors.append(f"$.sources[{index}]: established-media must use independent-secondary independence")
        if source_type == "social-media" and tier != 4:
            errors.append(f"$.sources[{index}]: social-media must be Tier 4")
        if source_type == "social-media" and independence != "unverified":
            errors.append(f"$.sources[{index}]: social-media must use unverified independence")
        if source_type == "company-disclosure" and (tier != 1 or independence != "self-reported"):
            errors.append(f"$.sources[{index}]: company-disclosure must be Tier 1 with self-reported independence")
        if source_type in {"court-record", "regulator-action"}:
            if tier not in {1, 2} or independence not in {"official-primary", "official-summary"}:
                errors.append(
                    f"$.sources[{index}]: {source_type} must be Tier 1/2 with official-primary or official-summary independence"
                )


def _validate_scores(bundle: dict[str, Any], errors: list[str]) -> None:
    for case_index, case in enumerate(bundle.get("cases", [])):
        actual = case.get("investment_materiality", {})
        factors = actual.get("factors", {})
        for name, weight in FACTOR_WEIGHTS.items():
            factor = factors.get(name, {})
            actual_weight = factor.get("weight")
            if isinstance(actual_weight, (int, float)) and not math.isclose(actual_weight, weight, abs_tol=1e-9):
                errors.append(f"$.cases[{case_index}].investment_materiality.factors.{name}.weight: expected {weight}")
        try:
            expected = calculate_score({"factors": factors})
        except ScoreError as exc:
            errors.append(f"$.cases[{case_index}].investment_materiality: {exc}")
            continue
        for field in ("status", "score", "severity", "coverage_percent"):
            expected_value, actual_value = expected[field], actual.get(field)
            if isinstance(expected_value, float) and isinstance(actual_value, (int, float)):
                matches = math.isclose(expected_value, float(actual_value), abs_tol=1e-9)
            else:
                matches = expected_value == actual_value
            if not matches:
                errors.append(
                    f"$.cases[{case_index}].investment_materiality.{field}: "
                    f"expected {expected_value!r}, got {actual_value!r}"
                )
        for name in FACTOR_WEIGHTS:
            expected_value = expected["factors"][name]["contribution"]
            actual_value = factors.get(name, {}).get("contribution")
            if isinstance(expected_value, float) and isinstance(actual_value, (int, float)):
                matches = math.isclose(expected_value, float(actual_value), abs_tol=1e-9)
            else:
                matches = expected_value == actual_value
            if not matches:
                errors.append(
                    f"$.cases[{case_index}].investment_materiality.factors.{name}.contribution: "
                    f"expected {expected_value!r}, got {actual_value!r}"
                )


def _validate_summary(bundle: dict[str, Any], errors: list[str]) -> None:
    cases = bundle.get("cases", [])
    summary = bundle.get("entity_summary", {})
    if summary.get("case_count") != len(cases):
        errors.append(f"$.entity_summary.case_count: expected {len(cases)}")
    severities = Counter(case.get("investment_materiality", {}).get("severity") for case in cases)
    for severity in ("LOW", "MEDIUM", "HIGH", "INSUFFICIENT_DATA"):
        actual = summary.get("severity_counts", {}).get(severity)
        if actual != severities[severity]:
            errors.append(f"$.entity_summary.severity_counts.{severity}: expected {severities[severity]}")
    scores = [
        case.get("investment_materiality", {}).get("score")
        for case in cases
        if isinstance(case.get("investment_materiality", {}).get("score"), (int, float))
    ]
    expected_highest = max(scores) if scores else None
    actual_highest = summary.get("highest_case_score")
    if expected_highest is None or actual_highest is None:
        matches = expected_highest is actual_highest
    else:
        matches = math.isclose(float(expected_highest), float(actual_highest), abs_tol=1e-9)
    if not matches:
        errors.append(f"$.entity_summary.highest_case_score: expected {expected_highest!r}")


def _validate_research_status(bundle: dict[str, Any], errors: list[str]) -> None:
    status, cases, entity = bundle.get("research_status"), bundle.get("cases", []), bundle.get("entity", {})
    if status == "complete" and not cases:
        errors.append("$.research_status: complete requires at least one confirmed case")
    if status in {"no_verified_events", "entity_unresolved"} and cases:
        errors.append(f"$.research_status: {status} requires cases to be empty")
    if status == "no_verified_events" and not entity.get("source_ids"):
        errors.append("$.research_status: no_verified_events requires a source-confirmed entity")
    if status == "entity_unresolved" and entity.get("resolution_confidence") not in {"low", "unknown"}:
        errors.append("$.research_status: entity_unresolved requires low or unknown entity confidence")


def validate_bundle(bundle: Any, schema_path: Path = DEFAULT_SCHEMA) -> tuple[list[str], list[str]]:
    if not isinstance(bundle, dict):
        return ["$: bundle must be a JSON object"], []
    errors = _schema_errors(bundle, schema_path)
    warnings: list[str] = []
    if errors:
        return errors, warnings
    _validate_dates(bundle, errors)
    sources = _validate_sources(bundle, errors, warnings)
    entity = bundle.get("entity", {})
    if entity.get("resolution_confidence") in {"high", "medium"} and not entity.get("source_ids"):
        errors.append("$.entity.source_ids: resolved entities with high or medium confidence require source evidence")
    _validate_source_classification(bundle, errors)
    _case_source_rules(bundle, sources, errors)
    _validate_scores(bundle, errors)
    _validate_summary(bundle, errors)
    _validate_research_status(bundle, errors)
    if not bundle.get("cases") and not bundle.get("coverage", {}).get("limitations"):
        warnings.append("Empty case results should normally explain source or access limitations")
    return errors, warnings


def validation_result(bundle: Any, schema_path: Path = DEFAULT_SCHEMA) -> dict[str, Any]:
    errors, warnings = validate_bundle(bundle, schema_path)
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def write_json(data: dict[str, Any], output: Path | None) -> None:
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if output is None:
        sys.stdout.write(rendered)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate a litigation investment-research bundle.")
    parser.add_argument("--input", required=True, type=Path, help="Research bundle JSON")
    parser.add_argument("--output", type=Path, help="Optional validation-result JSON path; defaults to stdout")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA, help="JSON Schema path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        bundle = json.loads(args.input.read_text(encoding="utf-8"))
        result = validation_result(bundle, args.schema)
        if result["valid"]:
            write_json(result, args.output)
            return 0
        if args.output is not None:
            write_json(result, args.output)
        for error in result["errors"]:
            print(f"ERROR: {error}", file=sys.stderr)
        for warning in result["warnings"]:
            print(f"WARNING: {warning}", file=sys.stderr)
        return 1
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
