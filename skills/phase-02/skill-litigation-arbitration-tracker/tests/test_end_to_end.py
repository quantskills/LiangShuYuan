import copy
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from calculate_risk_score import calculate_score  # noqa: E402
from generate_report import generate_report  # noqa: E402
from validate_output import validate_bundle  # noqa: E402


def base_bundle():
    return json.loads((ROOT / "tests" / "fixtures" / "valid_bundle.json").read_text(encoding="utf-8"))


def score(values):
    factors = {
        name: {"score": value, "reason": f"Synthetic {name} anchor.", "source_ids": ["source-regulator"]}
        for name, value in values.items()
    }
    return calculate_score({"factors": factors})


def apply_score(bundle, materiality):
    bundle["cases"][0]["investment_materiality"] = materiality
    severity = materiality["severity"]
    bundle["entity_summary"]["severity_counts"] = {
        "LOW": int(severity == "LOW"),
        "MEDIUM": int(severity == "MEDIUM"),
        "HIGH": int(severity == "HIGH"),
        "INSUFFICIENT_DATA": int(severity == "INSUFFICIENT_DATA"),
    }
    bundle["entity_summary"]["highest_case_score"] = materiality["score"]


def test_synthetic_apple_format_standard_case_validates_and_renders():
    bundle = base_bundle()
    bundle["research_question"] = "Synthetic Apple-format regression scenario"
    bundle["entity"]["legal_name"] = "Apple Inc."
    bundle["entity"]["tickers"] = [{"symbol": "AAPL", "exchange": "NASDAQ"}]
    bundle["entity"]["aliases"] = ["Apple"]
    bundle["entity"]["subsidiaries_in_scope"] = []
    bundle["cases"][0]["case_title"] = "Synthetic Apple-format regulatory matter"
    errors, _ = validate_bundle(bundle)
    assert errors == []
    report = generate_report(bundle, "en")
    assert "Apple Inc." in report
    assert "Synthetic Apple-format regulatory matter" in report


def test_low_risk_case_stays_below_three_end_to_end():
    bundle = base_bundle()
    materiality = score({
        "financial_exposure": 2,
        "regulatory_impact": 0,
        "operational_dependency": 2,
        "reputation_impact": 2,
        "investor_attention": 2,
    })
    assert materiality["score"] < 3
    apply_score(bundle, materiality)
    errors, _ = validate_bundle(bundle)
    assert errors == []
    assert "LOW (complete)" in generate_report(bundle, "en")


def test_high_regulatory_risk_case_remains_a_case_score_not_company_score():
    bundle = copy.deepcopy(base_bundle())
    materiality = score({
        "financial_exposure": 8,
        "regulatory_impact": 10,
        "operational_dependency": 8,
        "reputation_impact": 6,
        "investor_attention": 8,
    })
    apply_score(bundle, materiality)
    errors, _ = validate_bundle(bundle)
    assert errors == []
    assert materiality["severity"] == "HIGH"
    assert "score" not in bundle["entity_summary"]
    assert bundle["entity_summary"]["highest_case_score"] == materiality["score"]
