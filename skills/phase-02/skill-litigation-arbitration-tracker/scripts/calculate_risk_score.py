#!/usr/bin/env python3
"""Calculate a deterministic evidence-aware litigation materiality score."""

from __future__ import annotations

import argparse
import json
import math
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any


class ScoreError(ValueError):
    pass


FACTOR_WEIGHTS: dict[str, float] = {
    "financial_exposure": 0.30,
    "regulatory_impact": 0.25,
    "operational_dependency": 0.20,
    "reputation_impact": 0.15,
    "investor_attention": 0.10,
}


def _round_half_up(value: float, places: int) -> float:
    quantum = Decimal("1").scaleb(-places)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def severity_for(score: float) -> str:
    if score < 3:
        return "LOW"
    if score < 6:
        return "MEDIUM"
    return "HIGH"


def _factor(name: str, raw: Any) -> dict[str, Any]:
    raw = {} if raw is None else raw
    if not isinstance(raw, dict):
        raise ScoreError(f"Factor {name!r} must be an object.")
    score = raw.get("score")
    reason = raw.get("reason", "Not provided; the factor remains unknown.")
    source_ids = raw.get("source_ids", [])
    if isinstance(score, bool) or (score is not None and not isinstance(score, (int, float))):
        raise ScoreError(f"Factor {name!r} score must be a number from 0 to 10 or null.")
    if score is not None:
        score = float(score)
        if not math.isfinite(score) or not 0 <= score <= 10:
            raise ScoreError(f"Factor {name!r} score must be between 0 and 10.")
    if not isinstance(reason, str) or not reason.strip():
        raise ScoreError(f"Factor {name!r} requires a non-empty reason.")
    if not isinstance(source_ids, list) or any(not isinstance(value, str) or not value for value in source_ids):
        raise ScoreError(f"Factor {name!r} source_ids must be non-empty strings.")
    if len(set(source_ids)) != len(source_ids):
        raise ScoreError(f"Factor {name!r} source_ids contains duplicates.")
    if score is not None and not source_ids:
        raise ScoreError(f"Factor {name!r} requires a source_id when scored.")
    weight = FACTOR_WEIGHTS[name]
    return {
        "score": score,
        "weight": weight,
        "reason": reason.strip(),
        "source_ids": source_ids,
        "contribution": None if score is None else _round_half_up(score * weight, 4),
    }


def calculate_score(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ScoreError("Input must be a JSON object.")
    raw_factors = payload.get("factors", payload)
    if not isinstance(raw_factors, dict):
        raise ScoreError("Input field 'factors' must be an object.")
    unexpected = sorted(set(raw_factors) - set(FACTOR_WEIGHTS))
    if unexpected:
        raise ScoreError("Unknown factors: " + ", ".join(unexpected))
    factors = {name: _factor(name, raw_factors.get(name)) for name in FACTOR_WEIGHTS}
    known_weight = sum(value["weight"] for value in factors.values() if value["score"] is not None)
    coverage = _round_half_up(known_weight * 100, 1)
    if coverage < 70:
        return {
            "status": "insufficient_data",
            "score": None,
            "severity": "INSUFFICIENT_DATA",
            "coverage_percent": coverage,
            "reason": f"Known factors cover {coverage:.1f}% of the framework; at least 70.0% is required.",
            "factors": factors,
        }
    weighted_sum = sum(value["contribution"] for value in factors.values() if value["contribution"] is not None)
    score = _round_half_up(weighted_sum / known_weight, 1)
    complete = math.isclose(known_weight, 1.0, abs_tol=1e-9)
    return {
        "status": "complete" if complete else "provisional",
        "score": score,
        "severity": severity_for(score),
        "coverage_percent": coverage,
        "reason": (
            "All five factors are supported by cited evidence."
            if complete
            else f"Known factors cover {coverage:.1f}% of the framework; the score is provisional."
        ),
        "factors": factors,
    }


def write_json(data: dict[str, Any], output: Path | None) -> None:
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if output is None:
        sys.stdout.write(rendered)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Calculate a 0-10 litigation investment-materiality score.")
    parser.add_argument("--input", required=True, type=Path, help="JSON file containing a factors object")
    parser.add_argument("--output", type=Path, help="Optional JSON output path; defaults to stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        write_json(calculate_score(json.loads(args.input.read_text(encoding="utf-8"))), args.output)
        return 0
    except (OSError, UnicodeError, json.JSONDecodeError, ScoreError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
