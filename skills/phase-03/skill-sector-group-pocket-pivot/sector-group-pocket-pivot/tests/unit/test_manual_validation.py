from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest
from sector_group_pocket_pivot.manual_validation import (
    AgreementStatus,
    calculate_agreement,
    calculate_status,
    load_sample_spec,
    sample_industry_dates,
    sample_stock_days,
)

_SCRIPT = Path(__file__).parents[2] / "scripts" / "sample_validation.py"
_SPEC = importlib.util.spec_from_file_location("sample_validation", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
sample_validation_main = _MODULE.main


def _candidate_rows() -> pd.DataFrame:
    dates = pd.date_range("2026-01-05", periods=20, freq="B")
    return pd.DataFrame(
        [
            {
                "analysis_date": date.strftime("%Y%m%d"),
                "symbol": f"S{stock:02d}",
                "industry_code": f"I{stock % 3:02d}",
            }
            for date in dates
            for stock in range(20)
        ]
    )


def test_sampling_is_deterministic_and_meets_required_coverage() -> None:
    candidates = _candidate_rows()

    first = sample_stock_days(candidates, days=20, stocks_per_day=20, seed=18)
    second = sample_stock_days(candidates, days=20, stocks_per_day=20, seed=18)

    pd.testing.assert_frame_equal(first, second)
    assert len(first) == 400
    assert first.groupby("analysis_date").size().eq(20).all()


def test_industry_sampling_requires_distinct_industry_dates() -> None:
    candidates = _candidate_rows()
    sample = sample_industry_dates(candidates, minimum=30, seed=18)

    assert len(sample) == 30
    assert sample[["analysis_date", "industry_code"]].drop_duplicates().shape[0] == 30


def test_sampling_reports_insufficient_coverage() -> None:
    with pytest.raises(ValueError, match="20 stocks per day"):
        sample_stock_days(_candidate_rows().iloc[:-1], days=20, stocks_per_day=20)


def test_agreement_and_status_are_explicit_for_unreviewed_samples() -> None:
    sample = pd.DataFrame(
        {
            "calculated": ["signal", "no_signal", "signal"],
            "manual": [None, None, None],
            "reviewed": [False, False, False],
            "matches": [None, None, None],
        }
    )

    result = calculate_agreement(sample, minimum_reviewed=400)

    assert result.compared == 0
    assert result.agreement_rate is None
    assert result.status is AgreementStatus.INCOMPLETE
    assert (
        calculate_status(None, reviewed_count=0, minimum_reviewed=400) is AgreementStatus.INCOMPLETE
    )


def test_agreement_rate_uses_only_reviewed_rows_and_matches() -> None:
    sample = pd.DataFrame(
        {
            "calculated": ["signal", "signal", "no_signal", "no_signal"],
            "manual": ["signal", "no_signal", "no_signal", "signal"],
            "reviewed": ["TRUE", "TRUE", "FALSE", "FALSE"],
            "matches": ["TRUE", "FALSE", None, None],
        }
    )

    result = calculate_agreement(sample, minimum_reviewed=2)

    assert result.compared == 2
    assert result.agreements == 1
    assert result.agreement_rate == pytest.approx(0.5)
    assert result.status is AgreementStatus.FAIL


def test_pass_requires_complete_stock_or_industry_minimum() -> None:
    sample = pd.DataFrame(
        {
            "calculated": ["signal"] * 400,
            "manual": ["signal"] * 400,
            "reviewed": [True] * 400,
            "matches": [True] * 400,
        }
    )

    stock_result = calculate_agreement(sample, minimum_reviewed=400)
    industry_result = calculate_agreement(sample.iloc[:29], minimum_reviewed=30)

    assert stock_result.status is AgreementStatus.PASS
    assert industry_result.status is AgreementStatus.INCOMPLETE


def test_agreement_status_uses_a_95_percent_threshold() -> None:
    sample = pd.DataFrame(
        {
            "calculated": ["signal"] * 19 + ["no_signal"],
            "manual": ["signal"] * 19 + ["signal"],
            "reviewed": [True] * 20,
            "matches": [True] * 19 + [False],
        }
    )

    result = calculate_agreement(sample, minimum_reviewed=20)

    assert result.compared == 20
    assert result.agreements == 19
    assert result.agreement_rate == pytest.approx(0.95)
    assert result.status is AgreementStatus.PASS
    assert calculate_status(0.949, reviewed_count=20, minimum_reviewed=20) is AgreementStatus.FAIL


def test_sample_spec_declares_required_coverage() -> None:
    path = Path(__file__).parents[1] / "fixtures" / "manual_validation" / "sample_fixture.json"
    spec = load_sample_spec(path)

    assert spec["trading_days"] == 20
    assert spec["stocks_per_day"] == 20
    assert spec["industry_date_combinations"] >= 30


def test_sample_validation_script_writes_templates_and_honest_status(tmp_path: Path) -> None:
    spec = Path(__file__).parents[1] / "fixtures" / "manual_validation" / "sample_fixture.json"

    assert sample_validation_main(["--spec", str(spec), "--output-dir", str(tmp_path)]) == 0

    status = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status["stock_rows"] == 400
    assert status["industry_date_rows"] == 60
    assert status["online_status"] == "NOT_RUN"
    assert status["agreement_status"] == "NOT_RUN"
    assert (tmp_path / "stock_review_template.csv").is_file()
    assert (tmp_path / "industry_review_template.csv").is_file()
    stock_header = (
        (tmp_path / "stock_review_template.csv").read_text(encoding="utf-8").splitlines()[0]
    )
    for field in (
        "calculated",
        "manual",
        "reviewed",
        "matches",
        "notes",
        "rule_version",
        "data_date",
    ):
        assert field in stock_header.split(",")
    assert status["rule_version"] == "v1.0.0"
    assert status["data_version"] == "panda-data-v1"
    assert status["industry_distinct_count"] == 3
    assert "NOT_RUN" in (tmp_path / "ANALYSIS_REPORT.md").read_text(encoding="utf-8")


def test_sample_validation_overall_status_prioritizes_incomplete_review(tmp_path: Path) -> None:
    spec = Path(__file__).parents[1] / "fixtures" / "manual_validation" / "sample_fixture.json"
    generated = tmp_path / "generated"
    assert sample_validation_main(["--spec", str(spec), "--output-dir", str(generated)]) == 0

    industry_review = pd.read_csv(generated / "industry_review_template.csv")
    industry_review["reviewed"] = True
    industry_review["matches"] = True
    industry_review_path = tmp_path / "industry_review.csv"
    industry_review.to_csv(industry_review_path, index=False)

    status_dir = tmp_path / "with_reviews"
    assert (
        sample_validation_main(
            [
                "--spec",
                str(spec),
                "--output-dir",
                str(status_dir),
                "--review-file",
                str(generated / "stock_review_template.csv"),
                "--industry-review-file",
                str(industry_review_path),
            ]
        )
        == 0
    )

    status = json.loads((status_dir / "status.json").read_text(encoding="utf-8"))
    assert status["stock_review_status"] == "INCOMPLETE"
    assert status["industry_review_status"] == "PASS"
    assert status["agreement_status"] == "INCOMPLETE"
