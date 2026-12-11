"""合成 CSV 数据集：只验证离线策略功能，不声称其为 PandaData 历史或真实净值。"""
from datetime import date, timedelta
from pathlib import Path

import pytest

from src.offline import minute_execution_volumes, research_backtest


from src.submission_demo import synthetic_inputs as fixture


def run(data, *, placebos=2):
    return research_backtest(*data[:6], sectors=["synthetic_0", "synthetic_1", "synthetic_2"],
                             oos_start=data[6][61], placebos=placebos)


def test_three_sector_offline_returns_fee_adjusted_strategy_controls_and_placebos():
    result = run(fixture())
    assert result["coverage"]["structural_coverage_pass"]
    assert result["coverage"]["oos_execution_days"] == 253
    assert len(result["placebo_total_returns"]) == 2
    assert 0 < result["placebo_empirical_upper_tail_p"] <= 1
    assert set(result["slippage_stress_ticks_2_4"]) == {"2", "4"}
    assert set(result["metrics"]) == {"strategy", "equal", "direction"}
    assert all(m["oos_days"] == 253 and m["fee_total"] > 0 and m["trade_lots"] > 0
               for m in result["metrics"].values())
    assert result["classification"] == "offline_research_conditional_on_unverified_upstream_PIT"
    assert len(result["ledger"]["strategy"]) == 253
    assert all(abs(row.equity_after - row.equity_before - row.net_pnl) < 1e-8
               for row in result["ledger"]["strategy"])


def test_missing_fee_or_window_volume_cannot_generate_false_zero_fee_result():
    data = list(fixture())
    data[3] = data[3][:-1]
    with pytest.raises(ValueError, match="缺决策时已知"):
        run(data, placebos=1)
    data = list(fixture())
    data[5] = []
    with pytest.raises(ValueError, match="缺目标执行时段真实分钟量"):
        run(data, placebos=1)


def test_cli_serializes_machine_readable_outputs_after_stubbed_source_gate(monkeypatch):
    """源审计在此测试中是 stub；合成数据绝非经审计的 PandaData 转储。"""
    from src import run_offline
    from src.source_audit import SOURCE_INPUTS
    data = fixture()
    mapping = {"raw/future_daily.csv": data[0], "raw/dominant.csv": data[1],
               "raw/future_min.csv": data[5], "config/sector_membership.csv": data[2],
               "config/fees.csv": data[3], "config/contract_rules.csv": data[4]}
    monkeypatch.setattr(run_offline, "audit", lambda _: {
        "verified_paths": list(SOURCE_INPUTS), "issues": ["UNVERIFIED_SEMANTICS: synthetic test stub"]})
    root = Path("synthetic_test_project")
    written = {}
    monkeypatch.setattr(run_offline, "csv_rows", lambda path, required: mapping[str(path.relative_to(root)).replace("\\", "/")])
    monkeypatch.setattr(Path, "mkdir", lambda self, **kwargs: None)
    monkeypatch.setattr(Path, "write_text", lambda self, text, **kwargs: written.__setitem__(str(self), text))
    monkeypatch.setattr(run_offline, "_write_csv", lambda path, columns, rows: written.__setitem__(str(path), (columns, rows)))
    report = run_offline.execute(root, root / "results",
                                 sectors=["synthetic_0", "synthetic_1", "synthetic_2"],
                                 oos_start=data[6][61], initial_equity=10_000_000, placebos=2)
    assert report["metrics"]["strategy"]["fee_total"] > 0
    assert '"offline_research_conditional_on_unverified_upstream_PIT"' in written[str(root / "results/report.json")]
    assert len(written[str(root / "results/ledger_strategy.csv")][1]) == 253
    assert len(written[str(root / "results/placebo_returns.csv")][1]) == 2


def test_minutes_refuse_duplicate_or_night_session_misattribution():
    row = {"symbol": "T00.DCE", "trading_date": "20250702", "datetime": "2025-07-02 09:01:00", "volume": "100"}
    assert minute_execution_volumes([row]) == {("20250702", "T00.DCE"): 100}
    with pytest.raises(ValueError, match="重复"):
        minute_execution_volumes([row, row])
    with pytest.raises(ValueError, match="夜盘"):
        minute_execution_volumes([dict(row, trading_date="20250703")])
