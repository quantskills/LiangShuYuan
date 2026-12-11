from __future__ import annotations

import json
import math
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build import LynchPegConfig, build_lynch_peg_signals, run, sample_input
from backtest import run_sample_backtest
from export_production import to_build_result_rows


def check_standard_run() -> None:
    result = run(sample_input())
    signals = result["signals"]
    required = {
        "trade_date",
        "build_id",
        "symbol",
        "signal",
        "lynch_score",
        "peg",
        "pe_ttm",
        "profit_growth_pct",
        "buy_ratio",
        "risk_level",
        "block_reason",
        "data_version",
        "update_time",
    }
    missing = required - set(signals.columns)
    assert not missing, f"输出缺字段: {sorted(missing)}"
    assert len(signals) == 3
    assert set(signals["signal"]) == {"buy", "watch", "avoid"}
    good = signals.loc[signals["symbol"] == "GOOD"].iloc[0]
    assert good["signal"] == "buy"
    assert good["peg"] <= 1.0
    assert good["lynch_score"] >= 70


def check_validation_errors() -> None:
    try:
        run({"market_finance": pd.DataFrame([{"symbol": "GOOD"}])})
    except ValueError as exc:
        assert "缺少字段" in str(exc)
    else:
        raise AssertionError("缺字段未报错")

    data = sample_input()
    data["recommendation"] = pd.DataFrame()
    try:
        run(data)
    except ValueError as exc:
        assert "不能为空" in str(exc)
    else:
        raise AssertionError("空数据未报错")

    try:
        run([])
    except TypeError as exc:
        assert "dict" in str(exc)
    else:
        raise AssertionError("非法 input_data 类型未报错")


def check_no_future_report_leakage() -> None:
    base = sample_input()
    altered = sample_input()
    future = pd.DataFrame([{
        "symbol": "GOOD",
        "date": "20270101",
        "quarter": "2026q4",
        "operating_revenue": 100000.0,
        "net_profit_cut": 100000.0,
        "np_parent_owners": 100000.0,
        "net_operate_cashflow": 100000.0,
        "eps_cut_epscut": 100.0,
    }])
    altered["fina_reports"] = pd.concat([altered["fina_reports"], future], ignore_index=True)

    scan_a = run(base)["signals"]
    scan_b = run(altered)["signals"]
    good_a = scan_a.loc[scan_a["symbol"] == "GOOD"].iloc[0]
    good_b = scan_b.loc[scan_b["symbol"] == "GOOD"].iloc[0]
    assert math.isclose(good_a["profit_growth_pct"], good_b["profit_growth_pct"], abs_tol=1e-12)
    assert good_a["latest_quarter"] == good_b["latest_quarter"]


def check_peg_fallback_from_pe_and_growth() -> None:
    data = sample_input()
    data["market_finance"] = data["market_finance"].copy()
    data["market_finance"].loc[data["market_finance"]["symbol"] == "GOOD", "curr_peg_ttm"] = float("nan")
    signals = run(data)["signals"]
    good = signals.loc[signals["symbol"] == "GOOD"].iloc[0]
    assert good["peg_source"] == "pe_div_profit_growth"
    assert math.isclose(good["peg"], 18.0 / 28.0, rel_tol=0, abs_tol=1e-6)


def check_direct_function_contract() -> None:
    data = sample_input()
    signals = build_lynch_peg_signals(
        data["recommendation"],
        data["market_finance"],
        data["fina_reports"],
        config=LynchPegConfig(as_of_date="2026-07-18"),
    )
    assert {"buy", "watch", "avoid"} >= set(signals["signal"])
    assert signals["symbol"].duplicated().sum() == 0


def check_production_result_contract() -> None:
    signals = run(sample_input())["signals"]
    production = to_build_result_rows(signals)
    required = {
        "trade_date",
        "build_id",
        "build_name",
        "target_id",
        "result_type",
        "result_value",
        "result_json",
        "data_version",
        "update_time",
    }
    missing = required - set(production.columns)
    assert not missing, f"生产结果缺字段: {sorted(missing)}"
    assert production[["trade_date", "build_id", "target_id", "result_type"]].duplicated().sum() == 0
    for payload in production["result_json"]:
        parsed = json.loads(payload)
        assert "symbol" in parsed
        assert parsed["signal"] in {"buy", "watch", "avoid"}


def check_backtest_contract() -> None:
    result = run_sample_backtest(output_dir="backtest-output-sample")
    monthly = result["monthly_returns"]
    holdings = result["holdings"]
    assert not monthly.empty
    assert not holdings.empty
    assert {"portfolio_return", "benchmark_return", "portfolio_nav"} <= set(monthly.columns)
    assert {"symbol", "weight", "period_return", "selection_rank"} <= set(holdings.columns)
    assert monthly["tradable_count"].min() > 0
    assert result["summary"]["metrics"]["period_count"] == len(monthly["portfolio_return"].dropna())


if __name__ == "__main__":
    check_standard_run()
    check_validation_errors()
    check_no_future_report_leakage()
    check_peg_fallback_from_pe_and_growth()
    check_direct_function_contract()
    check_production_result_contract()
    check_backtest_contract()
    print("lynch-peg-hunter 验证通过：正常输入、异常输入、空数据、未来函数防护、PEG回退和输出契约均有效")
