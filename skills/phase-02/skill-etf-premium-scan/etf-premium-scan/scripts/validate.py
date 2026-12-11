from __future__ import annotations

import math
from datetime import datetime

import pandas as pd

from scan import ScanConfig, build_scan_result


def _history(fund_codes: list[str], end_date: str = "2026-05-27", periods: int = 60) -> pd.DataFrame:
    dates = pd.bdate_range(end=end_date, periods=periods)
    rows = []
    pattern = [-100.0, 100.0] * (periods // 2 + 1)
    for code in fund_codes:
        for date, premium_bp in zip(dates, pattern):
            rows.append({
                "trade_date": date.strftime("%Y-%m-%d"),
                "fund_code": code,
                "premium_bp": premium_bp,
            })
    return pd.DataFrame(rows)


def _base_inputs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    cr = pd.DataFrame([
        {
            "trade_date": "2026-05-28",
            "fund_code": "510001.SH",
            "fund_name": "境内宽基ETF",
            "creation_unit": 1_000_000,
            "cash_component": 0,
            "creation_status": "允许",
            "redemption_status": "允许",
        },
        {
            "trade_date": "2026-05-28",
            "fund_code": "510002.SH",
            "fund_name": "现金替代过高ETF",
            "creation_unit": 1_000_000,
            "cash_component": 0,
            "creation_status": "允许",
            "redemption_status": "允许",
        },
        {
            "trade_date": "2026-05-28",
            "fund_code": "513001.SH",
            "fund_name": "纳指跨境ETF",
            "creation_unit": 1_000_000,
            "cash_component": 0,
            "creation_status": "允许",
            "redemption_status": "允许",
        },
    ])
    constituents = pd.DataFrame([
        # 510001: 停牌成分被视为现金替代，比例 4%，不剔除。
        {
            "trade_date": "2026-05-28",
            "fund_code": "510001.SH",
            "component_code": "000001.SZ",
            "quantity": 960_000,
            "valuation_price": 1.0,
            "amount": 50_000_000,
            "cash_substitute_flag": "禁止",
            "trade_status": 0,
        },
        {
            "trade_date": "2026-05-28",
            "fund_code": "510001.SH",
            "component_code": "000002.SZ",
            "quantity": 40_000,
            "cash_substitute_amount": 40_000,
            "amount": 5_000_000,
            "cash_substitute_flag": "必须现金替代",
            "trade_status": 1,
        },
        # 510002: 现金替代比例 6%，必须剔除。
        {
            "trade_date": "2026-05-28",
            "fund_code": "510002.SH",
            "component_code": "000003.SZ",
            "quantity": 940_000,
            "valuation_price": 1.0,
            "amount": 50_000_000,
            "cash_substitute_flag": "禁止",
            "trade_status": 0,
        },
        {
            "trade_date": "2026-05-28",
            "fund_code": "510002.SH",
            "component_code": "000004.SZ",
            "quantity": 60_000,
            "cash_substitute_amount": 60_000,
            "amount": 5_000_000,
            "cash_substitute_flag": "必须现金替代",
            "trade_status": 1,
        },
        # 513001: 跨境 ETF，要求更高 z-score 阈值。
        {
            "trade_date": "2026-05-28",
            "fund_code": "513001.SH",
            "component_code": "AAPL.US",
            "quantity": 1_000_000,
            "valuation_price": 1.0,
            "amount": 100_000_000,
            "cash_substitute_flag": "禁止",
            "trade_status": 0,
        },
    ])
    daily = pd.DataFrame([
        {"trade_date": "2026-05-28", "fund_code": "510001.SH", "fund_name": "境内宽基ETF", "close": 1.03, "amount": 200_000_000},
        {"trade_date": "2026-05-28", "fund_code": "510002.SH", "fund_name": "现金替代过高ETF", "close": 0.97, "amount": 200_000_000},
        {"trade_date": "2026-05-28", "fund_code": "513001.SH", "fund_name": "纳指跨境ETF", "close": 1.02, "amount": 200_000_000},
    ])
    return cr, constituents, daily


def check_scan_contract() -> None:
    cr, constituents, daily = _base_inputs()
    config = ScanConfig(
        funding_rate_bp_per_day=1.0,
        tax_fee_bp_discount=5.0,
        tax_fee_bp_premium=1.0,
        min_net_edge_bp=0.0,
    )
    scan, detail = build_scan_result(
        cr,
        constituents,
        daily,
        premium_history=_history(["510001.SH", "510002.SH", "513001.SH"]),
        config=config,
        update_time="2026-05-28T15:30:00",
    )
    required = {
        "trade_date",
        "fund_code",
        "iopv",
        "premium_bp",
        "premium_zscore",
        "cr_implied_iopv",
        "iopv_rel_diff",
        "iopv_reconciliation_status",
        "adjusted_cash_component",
        "cash_component_overlap_risk",
        "cash_substitution_ratio",
        "impact_cost_bp",
        "net_edge_bp",
        "direction",
        "signal",
        "block_reason",
    }
    missing = required - set(scan.columns)
    assert not missing, f"主结果缺字段: {sorted(missing)}"
    assert {"trade_date", "fund_code", "component_code", "component_value"} <= set(detail.columns)
    assert scan[["trade_date", "fund_code"]].duplicated().sum() == 0
    assert detail[["trade_date", "fund_code", "component_code"]].duplicated().sum() == 0


def check_cash_substitution_gate() -> None:
    cr, constituents, daily = _base_inputs()
    scan, _ = build_scan_result(
        cr,
        constituents,
        daily,
        premium_history=_history(["510001.SH", "510002.SH", "513001.SH"]),
        update_time="2026-05-28T15:30:00",
    )
    pass_row = scan.loc[scan["fund_code"] == "510001.SH"].iloc[0]
    blocked_row = scan.loc[scan["fund_code"] == "510002.SH"].iloc[0]
    assert pass_row["cash_substitution_ratio"] <= 0.05
    assert "cash_substitution_ratio_gt_5pct" not in pass_row["block_reason"]
    assert blocked_row["cash_substitution_ratio"] > 0.05
    assert blocked_row["signal"] == "blocked"
    assert "cash_substitution_ratio_gt_5pct" in blocked_row["block_reason"]


def check_stop_to_cash_substitution() -> None:
    cr, constituents, daily = _base_inputs()
    scan, detail = build_scan_result(
        cr,
        constituents,
        daily,
        premium_history=_history(["510001.SH", "510002.SH", "513001.SH"]),
        update_time="2026-05-28T15:30:00",
    )
    risk = detail[(detail["fund_code"] == "510001.SH") & (detail["component_code"] == "000002.SZ")].iloc[0]
    row = scan.loc[scan["fund_code"] == "510001.SH"].iloc[0]
    assert bool(risk["is_suspended"])
    assert bool(risk["is_cash_substitute"])
    assert abs(row["cash_substitution_ratio"] - 0.04) < 1e-9


def check_zscore_no_future_function() -> None:
    cr, constituents, daily = _base_inputs()
    hist = _history(["510001.SH", "510002.SH", "513001.SH"])
    scan_a, _ = build_scan_result(cr, constituents, daily, premium_history=hist)

    future = pd.concat([
        hist,
        pd.DataFrame([{
            "trade_date": "2026-06-01",
            "fund_code": "510001.SH",
            "premium_bp": -9999.0,
        }]),
    ], ignore_index=True)
    scan_b, _ = build_scan_result(cr, constituents, daily, premium_history=future)

    za = scan_a.loc[scan_a["fund_code"] == "510001.SH", "premium_zscore"].iloc[0]
    zb = scan_b.loc[scan_b["fund_code"] == "510001.SH", "premium_zscore"].iloc[0]
    assert math.isclose(za, zb, rel_tol=0, abs_tol=1e-12)


def check_cross_border_threshold() -> None:
    cr, constituents, daily = _base_inputs()
    scan, _ = build_scan_result(
        cr,
        constituents,
        daily,
        premium_history=_history(["510001.SH", "510002.SH", "513001.SH"]),
        update_time="2026-05-28T15:30:00",
    )
    row = scan.loc[scan["fund_code"] == "513001.SH"].iloc[0]
    assert bool(row["is_cross_border"])
    assert row["z_threshold_used"] > 2.0


def check_missing_price_blocks() -> None:
    cr, constituents, daily = _base_inputs()
    bad = constituents.copy()
    mask = (bad["fund_code"] == "510001.SH") & (bad["component_code"] == "000001.SZ")
    bad.loc[mask, "valuation_price"] = float("nan")
    scan, _ = build_scan_result(
        cr,
        bad,
        daily,
        premium_history=_history(["510001.SH", "510002.SH", "513001.SH"]),
        update_time="2026-05-28T15:30:00",
    )
    row = scan.loc[scan["fund_code"] == "510001.SH"].iloc[0]
    assert row["signal"] == "blocked"
    assert "missing_component_price" in row["block_reason"]


def check_iopv_reconciliation_blocks() -> None:
    cr, constituents, daily = _base_inputs()
    cr.loc[cr["fund_code"] == "510001.SH", "creation_unit_value"] = 500_000
    scan, _ = build_scan_result(
        cr,
        constituents,
        daily,
        premium_history=_history(["510001.SH", "510002.SH", "513001.SH"]),
        update_time="2026-05-28T15:30:00",
    )
    row = scan.loc[scan["fund_code"] == "510001.SH"].iloc[0]
    assert row["iopv_reconciliation_status"] == "failed"
    assert row["iopv_rel_diff"] > 0.05
    assert row["signal"] == "blocked"
    assert "iopv_reconciliation_failed" in row["block_reason"]


def check_cash_component_overlap_guard() -> None:
    cr, constituents, daily = _base_inputs()
    cr.loc[cr["fund_code"] == "510001.SH", "cash_component"] = 40_000
    scan, _ = build_scan_result(
        cr,
        constituents,
        daily,
        premium_history=_history(["510001.SH", "510002.SH", "513001.SH"]),
        update_time="2026-05-28T15:30:00",
    )
    row = scan.loc[scan["fund_code"] == "510001.SH"].iloc[0]
    assert bool(row["cash_component_overlap_risk"])
    assert bool(row["cash_component_overlap_blocked"])
    assert row["signal"] == "blocked"
    assert "cash_component_overlap_unconfirmed" in row["block_reason"]

    adjusted, _ = build_scan_result(
        cr,
        constituents,
        daily,
        premium_history=_history(["510001.SH", "510002.SH", "513001.SH"]),
        config=ScanConfig(cash_component_includes_substitutions=True),
        update_time="2026-05-28T15:30:00",
    )
    adjusted_row = adjusted.loc[adjusted["fund_code"] == "510001.SH"].iloc[0]
    assert not bool(adjusted_row["cash_component_overlap_blocked"])
    assert math.isclose(adjusted_row["cash_component_overlap_amount"], 40_000, rel_tol=0, abs_tol=1e-12)
    assert math.isclose(adjusted_row["adjusted_cash_component"], 0.0, rel_tol=0, abs_tol=1e-12)
    assert "cash_component_overlap_unconfirmed" not in adjusted_row["block_reason"]


if __name__ == "__main__":
    check_scan_contract()
    check_cash_substitution_gate()
    check_stop_to_cash_substitution()
    check_zscore_no_future_function()
    check_cross_border_threshold()
    check_missing_price_blocks()
    check_iopv_reconciliation_blocks()
    check_cash_component_overlap_guard()
    print("ETF 折溢价扫描验证通过：字段契约、现金替代、停牌、z-score、跨境阈值、IOPV复核和现金项重叠防护均有效")
