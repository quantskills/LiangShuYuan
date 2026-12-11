import sys
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from calculate_risk_score import ScoreError, calculate_score, severity_for  # noqa: E402


def factor(score, source="source-a"):
    return {"score": score, "reason": "Synthetic evidence anchor.", "source_ids": [] if score is None else [source]}


def test_complete_weighted_score_and_contributions():
    result = calculate_score({"factors": {
        "financial_exposure": factor(2),
        "regulatory_impact": factor(8),
        "operational_dependency": factor(6),
        "reputation_impact": factor(4),
        "investor_attention": factor(6),
    }})
    assert result["status"] == "complete"
    assert result["coverage_percent"] == 100.0
    assert result["score"] == 5.0
    assert result["severity"] == "MEDIUM"
    assert result["factors"]["regulatory_impact"]["contribution"] == 2.0


def test_exactly_seventy_percent_is_provisional():
    result = calculate_score({"factors": {
        "financial_exposure": factor(None),
        "regulatory_impact": factor(8),
        "operational_dependency": factor(8),
        "reputation_impact": factor(4),
        "investor_attention": factor(8),
    }})
    assert result["coverage_percent"] == 70.0
    assert result["status"] == "provisional"
    assert result["score"] == 7.1
    assert result["severity"] == "HIGH"


def test_below_threshold_has_no_score():
    result = calculate_score({"factors": {
        "financial_exposure": factor(2),
        "regulatory_impact": factor(4),
        "operational_dependency": factor(None),
        "reputation_impact": factor(None),
        "investor_attention": factor(None),
    }})
    assert result["coverage_percent"] == 55.0
    assert result["score"] is None
    assert result["severity"] == "INSUFFICIENT_DATA"


@pytest.mark.parametrize("score, expected", [(2.9, "LOW"), (3.0, "MEDIUM"), (5.9, "MEDIUM"), (6.0, "HIGH"), (10.0, "HIGH")])
def test_severity_boundaries(score, expected):
    assert severity_for(score) == expected


def test_scored_factor_without_source_is_rejected():
    with pytest.raises(ScoreError, match="requires a source_id"):
        calculate_score({"financial_exposure": {"score": 4, "reason": "No citation", "source_ids": []}})


def test_unknown_factor_is_rejected():
    with pytest.raises(ScoreError, match="Unknown factors"):
        calculate_score({"not_a_factor": factor(2)})


def test_total_uses_conventional_half_up_rounding():
    result = calculate_score({"factors": {
        "financial_exposure": factor(2.95),
        "regulatory_impact": factor(2.95),
        "operational_dependency": factor(2.95),
        "reputation_impact": factor(2.95),
        "investor_attention": factor(2.95),
    }})
    assert result["score"] == 3.0
    assert result["severity"] == "MEDIUM"
