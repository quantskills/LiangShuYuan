"""空输入与含实际行情但缺规则输入的前置门槛测试。"""
from pathlib import Path
from src.readiness import check, NEEDED


def test_missing_inputs_fail_closed(tmp_path):
    # An explicitly empty fixture, not the changing real research directory.
    result = check(tmp_path)
    assert not result["ready_for_formal_backtest"]
    assert any("config/fees.csv" in x for x in result["issues"])
    assert any("raw/future_min.csv" in x for x in result["issues"])
    assert not any("platform/run.json" in x for x in result["issues"])


def test_required_sources_include_fees_and_execution_volume_but_not_platform():
    assert "config/fees.csv" in NEEDED
    assert "raw/future_min.csv" in NEEDED
    assert "platform/run.json" not in NEEDED
    assert "available_at" in NEEDED["raw/dominant.csv"]
    assert "fee_close_today" in NEEDED["config/fees.csv"]
