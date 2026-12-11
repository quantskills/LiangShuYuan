"""Create an offline manual-validation sample and reviewer templates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
from sector_group_pocket_pivot.manual_validation import (
    AgreementStatus,
    build_fixture_candidates,
    calculate_agreement,
    load_sample_spec,
    sample_industry_dates,
    sample_stock_days,
)

_ROOT = Path(__file__).parents[1]
_DEFAULT_SPEC = _ROOT / "tests" / "fixtures" / "manual_validation" / "sample_fixture.json"


RULE_VERSION = "v1.0.0"
DATA_VERSION = "panda-data-v1"
STOCK_MINIMUM = 400
INDUSTRY_MINIMUM = 30


def _review_template(
    frame: pd.DataFrame,
    *,
    data_date: str,
    rule_version: str,
    industry: bool = False,
) -> pd.DataFrame:
    template = frame.copy()
    if industry:
        template["calculated"] = ""
    else:
        template = template.rename(
            columns={"reference_label": "calculated", "manual_label": "manual"}
        )
    template["manual"] = template.get("manual", "")
    template["reviewed"] = ""
    template["matches"] = ""
    template["notes"] = ""
    template["rule_version"] = rule_version
    template["data_date"] = data_date
    return template


def _report(
    status: dict[str, object], stock_rows: int, industry_rows: int, industry_count: int
) -> str:
    return "\n".join(
        [
            "# Manual validation sample",
            "",
            "- Mode: offline fixture generation only.",
            "- Online PandaData validation: **NOT_RUN**.",
            f"- Human review: **{status['human_review_status']}**.",
            f"- Stock-day rows: {stock_rows}; industry-date rows: {industry_rows}.",
            f"- Required complete review: stock {STOCK_MINIMUM}; industry-date combinations {INDUSTRY_MINIMUM}.",
            f"- Fixture industry provenance: {industry_count} distinct industries and {industry_rows} distinct industry-date combinations.",
            f"- Rule provenance: `{status['rule_version']}`; data provenance: `{status['data_version']}`; data date: `{status['data_date']}`.",
            f"- Agreement status: **{status['agreement_status']}**.",
            "- A fixture demonstrates code behavior; it is not evidence of live-data accuracy, manual agreement, endorsement, or investment usefulness.",
            "",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sample_validation")
    parser.add_argument("--spec", type=Path, default=_DEFAULT_SPEC)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--review-file", type=Path)
    parser.add_argument("--industry-review-file", type=Path)
    args = parser.parse_args(argv)

    spec = load_sample_spec(args.spec)
    candidates = build_fixture_candidates(spec)
    stock_sample = sample_stock_days(
        candidates,
        days=int(spec["trading_days"]),
        stocks_per_day=int(spec["stocks_per_day"]),
        seed=int(spec.get("seed", 18)),
    )
    industry_sample = sample_industry_dates(
        candidates,
        minimum=int(spec["industry_date_combinations"]),
        seed=int(spec.get("seed", 18)),
    )
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    stock_sample.to_csv(output / "stock_sample.csv", index=False)
    industry_sample.to_csv(output / "industry_date_sample.csv", index=False)
    rule_version = str(spec.get("rule_version", RULE_VERSION))
    data_version = str(spec.get("data_version", DATA_VERSION))
    data_date = str(spec.get("data_date", stock_sample["analysis_date"].max()))
    _review_template(stock_sample, data_date=data_date, rule_version=rule_version).to_csv(
        output / "stock_review_template.csv", index=False
    )
    _review_template(
        industry_sample, data_date=data_date, rule_version=rule_version, industry=True
    ).to_csv(output / "industry_review_template.csv", index=False)

    if args.review_file:
        stock_agreement = calculate_agreement(
            pd.read_csv(args.review_file), minimum_reviewed=STOCK_MINIMUM
        )
    else:
        stock_agreement = None
    if args.industry_review_file:
        industry_agreement = calculate_agreement(
            pd.read_csv(args.industry_review_file), minimum_reviewed=INDUSTRY_MINIMUM
        )
    else:
        industry_agreement = None

    if not args.review_file and not args.industry_review_file:
        overall_status = AgreementStatus.NOT_RUN
    elif (
        stock_agreement is None
        or industry_agreement is None
        or AgreementStatus.INCOMPLETE in (stock_agreement.status, industry_agreement.status)
    ):
        overall_status = AgreementStatus.INCOMPLETE
    elif AgreementStatus.FAIL in (stock_agreement.status, industry_agreement.status):
        overall_status = AgreementStatus.FAIL
    else:
        overall_status = AgreementStatus.PASS
    industry_count = int(industry_sample["industry_code"].nunique())
    stock_rate = stock_agreement.agreement_rate if stock_agreement else None
    industry_rate = industry_agreement.agreement_rate if industry_agreement else None
    status = {
        "mode": "offline_fixture",
        "online_status": AgreementStatus.NOT_RUN.value,
        "human_review_status": overall_status.value,
        "agreement_status": overall_status.value,
        "stock_review_status": stock_agreement.status.value
        if stock_agreement
        else AgreementStatus.NOT_RUN.value,
        "industry_review_status": industry_agreement.status.value
        if industry_agreement
        else AgreementStatus.NOT_RUN.value,
        "compared": stock_agreement.compared if stock_agreement else 0,
        "agreements": stock_agreement.agreements if stock_agreement else 0,
        "agreement_rate": stock_rate,
        "stock_agreement_rate": stock_rate,
        "industry_agreement_rate": industry_rate,
        "threshold": 0.95,
        "stock_rows": len(stock_sample),
        "industry_date_rows": len(industry_sample),
        "industry_distinct_count": industry_count,
        "stock_minimum_reviewed": STOCK_MINIMUM,
        "industry_minimum_reviewed": INDUSTRY_MINIMUM,
        "rule_version": rule_version,
        "data_version": data_version,
        "data_date": data_date,
        "fixture_provenance": str(args.spec),
        "spec": str(args.spec),
    }
    (output / "status.json").write_text(
        json.dumps(status, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    (output / "ANALYSIS_REPORT.md").write_text(
        _report(status, len(stock_sample), len(industry_sample), industry_count), encoding="utf-8"
    )
    print(json.dumps(status, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
