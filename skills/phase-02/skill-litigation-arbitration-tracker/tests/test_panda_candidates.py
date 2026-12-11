import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from prepare_panda_candidates import (  # noqa: E402
    CandidateError,
    main,
    prepare_candidates,
    validate_candidates,
)


def sample_record():
    return {
        "symbol": "000776.SZ",
        "name": "广发证券",
        "info_date": 20250101,
        "lawsuit_type": "CI",
        "filing_date": None,
        "case_summary": "证券虚假陈述责任纠纷",
        "case_intro": "案号：\n(2023)粤03民初5772号\n原告：陈卫福等12名投资者",
        "case_progress": "20250101：深圳中院适用特别代表人诉讼程序审理本案。",
        "involved_amount": "950,202.89",
        "currency_code": "CNY",
        "plaintiff": "陈卫福,李某",
        "defendant": "广发证券股份有限公司，其他被告",
        "first_court": "广东省深圳市中级人民法院",
        "first_judgment_date": None,
        "is_appeal_flg": "2",
        "appellant_type": None,
        "second_court": None,
        "second_judgment_date": None,
        "judgment_content": None,
        "remark": None,
    }


def envelope(records=None):
    records = [sample_record()] if records is None else records
    return {
        "endpoint": "/stock/getStockLitigationArbitrationData",
        "sdk_version": "0.0.12",
        "compatibility_status": "baseline",
        "resolution_source": "reader_module",
        "query": {
            "start_date": "20250101",
            "end_date": "20260430",
            "symbol": ["000776.SZ"],
            "lawsuit_type": ["CI"],
        },
        "result_status": "success-data" if records else "success-empty",
        "schema_status": "expected",
        "missing_expected_columns": [],
        "extra_columns": [],
        "row_count": len(records),
        "returned_rows": len(records),
        "truncated": False,
        "columns": list(sample_record()),
        "records": records,
    }


def test_document_example_becomes_candidate_only_and_validates():
    bundle = prepare_candidates(envelope(), generated_at="2026-08-01T00:00:00+00:00")
    validate_candidates(bundle)

    assert bundle["kind"] == "panda-litigation-candidates"
    assert bundle["candidate_count"] == 1
    assert "cases" not in bundle
    candidate = bundle["candidates"][0]
    assert candidate["verification_status"] == "candidate-only"
    assert candidate["official_source_required"] is True
    assert candidate["docket_numbers"] == ["(2023)粤03民初5772号"]
    assert candidate["financial_exposure"] == {"amount": 950202.89, "currency": "CNY"}
    assert candidate["appeal"]["flag"] == 2
    assert "investment_materiality" not in candidate
    assert candidate["raw_record"] == sample_record()


def test_candidate_id_is_stable_and_duplicate_rows_are_not_merged():
    record = sample_record()
    first = prepare_candidates(envelope([record]), generated_at="2026-08-01T00:00:00+00:00")
    second = prepare_candidates(envelope([record]), generated_at="2026-08-02T00:00:00+00:00")
    duplicate = prepare_candidates(envelope([record, record]), generated_at="2026-08-01T00:00:00+00:00")

    assert first["candidates"][0]["candidate_id"] == second["candidates"][0]["candidate_id"]
    assert duplicate["candidate_count"] == 2
    assert duplicate["candidates"][1]["candidate_id"].endswith("-2")


def test_invalid_types_become_null_with_warnings_and_raw_values_survive():
    record = sample_record()
    record.update(
        {
            "info_date": "20251399",
            "involved_amount": "not-a-number",
            "is_appeal_flg": "unknown",
            "lawsuit_type": "ZZ",
        }
    )
    candidate = prepare_candidates(
        envelope([record]), generated_at="2026-08-01T00:00:00+00:00"
    )["candidates"][0]

    assert candidate["info_date"] is None
    assert candidate["financial_exposure"]["amount"] is None
    assert candidate["appeal"]["flag"] is None
    assert candidate["lawsuit_type"] == {"code": "ZZ", "label": None}
    assert len(candidate["normalization_warnings"]) == 4
    assert candidate["raw_record"]["info_date"] == "20251399"


def test_empty_complete_envelope_is_valid():
    bundle = prepare_candidates(envelope([]), generated_at="2026-08-01T00:00:00+00:00")
    validate_candidates(bundle)
    assert bundle["candidate_count"] == 0
    assert bundle["candidates"] == []


def test_truncated_or_partial_envelope_is_rejected():
    truncated = envelope()
    truncated["truncated"] = True
    with pytest.raises(CandidateError, match="已截断"):
        prepare_candidates(truncated)

    partial = envelope()
    partial["row_count"] = 2
    with pytest.raises(CandidateError, match="并非完整结果"):
        prepare_candidates(partial)


def test_wrong_endpoint_is_rejected():
    bad = envelope()
    bad["endpoint"] = "/stock/other"
    with pytest.raises(CandidateError, match="端点不匹配"):
        prepare_candidates(bad)


def test_cli_writes_valid_candidate_file(tmp_path):
    source = tmp_path / "query.json"
    output = tmp_path / "candidates.json"
    source.write_text(json.dumps(envelope(), ensure_ascii=False), encoding="utf-8")

    assert main(["--input", str(source), "--output", str(output)]) == 0
    rendered = json.loads(output.read_text(encoding="utf-8"))
    validate_candidates(rendered)
    assert rendered["candidate_count"] == 1
