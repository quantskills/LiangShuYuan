from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from sector_group_pocket_pivot.models import SectorResult, SectorState
from sector_group_pocket_pivot.pipeline import ScanResult
from sector_group_pocket_pivot.reporting import build_sector_summary, render_markdown


def _result() -> ScanResult:
    sector = SectorResult(
        industry_code="801730",
        industry_name="测试行业",
        analysis_date="2026-08-12",
        state=SectorState.DAILY_GROUP_RESONANCE,
        eligible_members=8,
        signals=3,
        coverage=1.0,
        sector_rate=0.375,
        market_rate=0.0,
        fisher_pvalue=0.01,
        median_quality=72.0,
        rate_multiple=None,
        rate_multiple_infinite=True,
    )
    return ScanResult(
        analysis_date="2026-08-12",
        rule_version="v1.0.0",
        data_version="panda-data-v1",
        sectors=(sector,),
        pivots=(),
        stock_rejections=(),
        quality_metrics={"scanned": 8},
    )


def test_summary_validates_and_has_three_evidence_classes() -> None:
    summary = build_sector_summary(_result())
    schema = json.loads(
        (Path(__file__).parents[2] / "references" / "output.schema.json").read_text()
    )
    jsonschema.validate(summary, schema)
    evidence = summary["sectors"][0]["evidence"]
    assert {item["class"] for item in evidence} >= {"count_or_rate", "quality", "statistics"}


def test_markdown_is_constrained_and_contains_disclaimer() -> None:
    markdown = render_markdown(build_sector_summary(_result()))
    assert "2026-08-12" in markdown
    assert "覆盖" in markdown
    assert "证据" in markdown
    assert "警告" in markdown
    assert "仅供研究与教育" in markdown
    assert "72.0" in markdown


def test_summary_rejects_nonfinite_sector_numbers() -> None:
    result = _result()
    sector = replace(result.sectors[0], coverage=float("nan"))
    with pytest.raises(ValueError, match="finite"):
        build_sector_summary(replace(result, sectors=(sector,)))


def test_summary_rejects_nonfinite_numpy_real_numbers() -> None:
    result = _result()
    sector = replace(result.sectors[0], coverage=np.float64(np.nan))
    with pytest.raises(ValueError, match="finite"):
        build_sector_summary(replace(result, sectors=(sector,)))
