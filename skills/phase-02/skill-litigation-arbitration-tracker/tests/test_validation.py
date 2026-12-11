import copy
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from validate_output import main, validate_bundle  # noqa: E402


def fixture(name="valid_bundle.json"):
    return json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))


def errors_for(bundle):
    errors, _warnings = validate_bundle(bundle)
    return errors


def test_valid_and_empty_bundles_pass():
    assert errors_for(fixture()) == []
    assert errors_for(fixture("empty_bundle.json")) == []
    assert errors_for(fixture("no_verified_events_bundle.json")) == []


def test_unknown_source_reference_is_rejected():
    bundle = fixture()
    bundle["cases"][0]["current_status"]["source_ids"] = ["source-missing"]
    assert any("unknown source" in error for error in errors_for(bundle))


def test_tier_three_alone_cannot_confirm_case():
    bundle = fixture()
    for source in bundle["sources"]:
        source["tier"] = 3
        source["source_type"] = "established-media"
        source["independence"] = "independent-secondary"
    assert any("Tier 1/2" in error for error in errors_for(bundle))


def test_unverified_tier_one_source_cannot_confirm_case():
    bundle = fixture()
    for source in bundle["sources"]:
        source["verified"] = False
    assert any("verified Tier 1/2" in error for error in errors_for(bundle))


def test_unverified_claim_requires_tier_three_or_four_evidence():
    bundle = fixture("empty_bundle.json")
    bundle["unverified_claims"] = [{"claim": "Synthetic rumor", "evidence_source_ids": [], "reason": "No official support"}]
    assert any("requires at least one cited Tier 3/4" in error for error in errors_for(bundle))


def test_self_reported_source_alone_cannot_mark_confirmed():
    bundle = fixture()
    bundle["sources"] = [bundle["sources"][1]]
    bundle["entity"]["source_ids"] = ["source-filing"]
    bundle["coverage"]["searched_source_ids"] = ["source-filing"]
    case = bundle["cases"][0]
    case["source_ids"] = ["source-filing"]
    for field in case["field_source_ids"]:
        case["field_source_ids"][field] = ["source-filing"]
    for field in (case["parties"] + case["timeline"]):
        field["source_ids"] = ["source-filing"]
    case["financial_exposure"]["source_ids"] = ["source-filing"]
    case["current_status"]["source_ids"] = ["source-filing"]
    case["investment_impact"]["evidence_source_ids"] = ["source-filing"]
    for item in case["investment_materiality"]["factors"].values():
        item["source_ids"] = ["source-filing"]
    case["monitoring_items"] = []
    assert any("self-reported" in error for error in errors_for(bundle))


def test_score_tampering_is_detected():
    bundle = fixture()
    bundle["cases"][0]["investment_materiality"]["score"] = 8.8
    assert any("investment_materiality.score" in error and "expected 3.6" in error for error in errors_for(bundle))


def test_schema_version_error_is_detected():
    bundle = copy.deepcopy(fixture())
    bundle["schema_version"] = "2.0.0"
    assert any("schema_version" in error for error in errors_for(bundle))


def test_missing_required_case_field_is_detected():
    bundle = fixture()
    del bundle["cases"][0]["monitoring_items"]
    assert any("monitoring_items" in error and "required" in error for error in errors_for(bundle))


def test_future_timeline_metric_and_access_dates_are_rejected():
    bundle = fixture()
    bundle["coverage"]["search_log"][0]["checked_at"] = "2026-07-01"
    bundle["sources"][0]["accessed_at"] = "2026-07-01"
    bundle["cases"][0]["timeline"][0]["date"] = "2026-07-01"
    bundle["cases"][0]["financial_exposure"]["relative_metric"]["as_of_date"] = "2026-07-01"
    errors = errors_for(bundle)
    assert any("search_log[0].checked_at" in error for error in errors)
    assert any("accessed_at must not be later" in error for error in errors)
    assert any("timeline[0].date may be later" in error for error in errors)
    assert any("relative_metric.as_of_date must not be later" in error for error in errors)


def test_field_level_sources_and_financial_pairing_are_enforced():
    bundle = fixture()
    case = bundle["cases"][0]
    case["field_source_ids"]["case_title"] = []
    case["timeline"][0]["source_ids"] = []
    case["financial_exposure"]["amount"] = 100
    case["financial_exposure"]["currency"] = None
    case["financial_exposure"]["basis"] = "unknown"
    case["financial_exposure"]["relative_metric"] = {
        "metric": None,
        "percentage": 1.0,
        "as_of_date": None,
        "source_ids": [],
    }
    errors = errors_for(bundle)
    assert any("field_source_ids.case_title" in error for error in errors)
    assert any("timeline[0].source_ids" in error for error in errors)
    assert any("known amount requires currency" in error for error in errors)
    assert any("percentage requires metric" in error for error in errors)


def test_source_classification_is_enforced():
    bundle = fixture("empty_bundle.json")
    bundle["sources"][0]["source_type"] = "established-media"
    assert any("established-media must be Tier 3" in error for error in errors_for(bundle))


def test_official_source_classification_is_enforced():
    bundle = fixture()
    bundle["sources"][0]["tier"] = 3
    bundle["sources"][0]["independence"] = "independent-secondary"
    assert any("regulator-action must be Tier 1/2" in error for error in errors_for(bundle))


def test_future_scheduled_timeline_event_is_allowed():
    bundle = fixture()
    event = bundle["cases"][0]["timeline"][0]
    event["date"] = "2026-07-15"
    event["event_status"] = "scheduled"
    assert errors_for(bundle) == []


def test_resolved_entity_requires_source_evidence():
    bundle = fixture()
    bundle["entity"]["source_ids"] = []
    assert any("resolved entities" in error for error in errors_for(bundle))


def test_research_status_distinguishes_unresolved_and_no_events():
    unresolved = fixture("empty_bundle.json")
    unresolved["research_status"] = "no_verified_events"
    assert any("source-confirmed entity" in error for error in errors_for(unresolved))
    no_events = fixture("no_verified_events_bundle.json")
    no_events["research_status"] = "complete"
    assert any("complete requires" in error for error in errors_for(no_events))


def test_invalid_cli_writes_diagnostics_to_stderr(tmp_path, capsys):
    bundle = fixture()
    bundle["schema_version"] = "2.0.0"
    input_path = tmp_path / "invalid.json"
    input_path.write_text(json.dumps(bundle), encoding="utf-8")
    assert main(["--input", str(input_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "ERROR:" in captured.err
    assert "schema_version" in captured.err
