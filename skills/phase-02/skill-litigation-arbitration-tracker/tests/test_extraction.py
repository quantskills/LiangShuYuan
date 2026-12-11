import sys
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from extract_case_info import ExtractionError, extract_document  # noqa: E402


def _payload(text):
    return {
        "text": text,
        "source": {
            "id": "source-test",
            "title": "Synthetic legal record",
            "url": "https://example.invalid/record",
            "tier": 1,
        },
        "entity_context": {
            "legal_name": "Example Pharma, Inc.",
            "aliases": ["Example Pharma", "示例药业"],
        },
    }


def test_multilingual_dates_amounts_entity_and_topics_are_candidates_only():
    result = extract_document(_payload(
        "On May 18, 2023, Example Pharma filed a patent lawsuit seeking US$100 million. "
        "示例药业于2024年6月30日披露仲裁请求人民币2亿元。"
    ))
    candidate = result["candidates"][0]
    assert result["extraction_status"] == "candidate_only"
    assert candidate["candidate_only"] is True
    assert {item["value"] for item in candidate["dates"]} >= {"2023-05-18", "2024-06-30"}
    assert {item["currency"] for item in candidate["amounts"]} >= {"USD", "CNY"}
    assert "patent-ip" in {item["value"] for item in candidate["topics"]}
    assert "Example Pharma, Inc." in {item["value"] for item in candidate["entities"]}


def test_distinct_docket_paragraphs_create_multiple_candidates():
    result = extract_document(_payload(
        "Civil Action No. 1:25-cv-00001 alleges a contract breach.\n\n"
        "Case No. 2:25-cv-00002 concerns an antitrust investigation."
    ))
    assert len(result["candidates"]) == 2
    assert all(candidate["docket_numbers"] for candidate in result["candidates"])


def test_conflicting_amount_candidates_are_preserved_not_resolved():
    result = extract_document(_payload(
        "The civil complaint seeks US$100 million, while the issuer disputes that figure and estimates US$20 million."
    ))
    amounts = {item["value"] for item in result["candidates"][0]["amounts"]}
    assert amounts == {100_000_000.0, 20_000_000.0}
    assert any("Verify every candidate" in warning for warning in result["candidates"][0]["warnings"])


@pytest.mark.parametrize("payload", [
    {},
    {"text": "x", "source": {"id": "s", "title": "t", "url": "u", "tier": 5}},
    {"text": "x", "source": {"id": "s", "title": "t", "url": "u", "tier": True}},
])
def test_invalid_input_is_rejected(payload):
    with pytest.raises(ExtractionError):
        extract_document(payload)
