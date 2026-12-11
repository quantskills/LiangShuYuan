import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from generate_report import ReportError, generate_report  # noqa: E402


def fixture(name="valid_bundle.json"):
    return json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))


def test_english_report_matches_bundle_content():
    bundle = fixture()
    report = generate_report(bundle, "en")
    assert "# Litigation, Arbitration and Regulatory Investment Memo" in report
    assert bundle["entity"]["legal_name"] in report
    assert bundle["cases"][0]["case_title"] in report
    assert "3.6/10 — MEDIUM (provisional)" in report
    assert bundle["sources"][0]["url"] in report
    assert "## Search Coverage Log" in report
    assert "paywall-not-accessed" in report


def test_chinese_report_and_empty_semantics():
    report = generate_report(fixture("no_verified_events_bundle.json"), "zh")
    assert "# 诉讼、仲裁与监管投资研究备忘录" in report
    assert "未发现已验证事件" in report
    assert "不表示该实体不存在任何法律事项" in report
    assert "案件数: 0" in report
    assert "最高单案分: —" in report
    assert "Case count:" not in report


def test_unresolved_entity_report_requests_identity_evidence():
    report = generate_report(fixture("empty_bundle.json"), "zh")
    assert "未能从官方来源唯一确认研究实体" in report
    assert "未创建案件或评分" in report
    assert "CIK" in report


def test_invalid_bundle_is_not_rendered():
    bundle = fixture()
    bundle["cases"][0]["investment_materiality"]["score"] = 9.9
    with pytest.raises(ReportError, match="validation"):
        generate_report(bundle, "en")
