#!/usr/bin/env python3
"""
preferred_stock_monitor 单元测试 — 纯本地 mock，不依赖 PandaAI 账号。

覆盖：DDM 估值、累积/非累积区分、AT1 转股稀释、静默失败告警、缺失字段容错。

Usage:
  python test_preferred_stock_monitor.py
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from data import (  # noqa: E402
    PreferredStockData,
    process_data,
    _compute_ddm_metrics,
    _compute_at1_risk,
    classify_accumulation,
    _fetch_or_empty,
    DDM_REQUIRED_RETURN,
    AT1_RISK_MED,
    AT1_RISK_LOW,
)

passed = 0
failed = 0


def assert_eq(actual, expected, msg: str, tol: float | None = None):
    global passed, failed
    ok = False
    if tol is not None and isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        ok = abs(actual - expected) <= tol
    else:
        ok = actual == expected
    if ok:
        passed += 1
        print(f"  ✅ {msg}")
    else:
        failed += 1
        print(f"  ❌ {msg}")
        print(f"      期望: {expected!r}")
        print(f"      实际: {actual!r}")


def assert_true(cond: bool, msg: str):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ✅ {msg}")
    else:
        failed += 1
        print(f"  ❌ {msg}")


# ── mock 数据 ─────────────────────────────────────────────


def _mock_detail() -> pd.DataFrame:
    """3 只优先股：宁行优01(累积/可转股)、农行优1(非累积/不可转股)、浦发优2(累积/可转股+强制转股)。"""
    return pd.DataFrame({
        "symbol": ["140001.SZ", "360001.SH", "360002.SH"],
        "name": ["宁行优01", "农行优1", "浦发优2"],
        "exchange": ["SZ", "SH", "SH"],
        "face_value": [100, 100, 100],
        "dividend_yield": [5.0, 4.5, 5.5],          # 票面股息率 %
        "is_accumulated": [1, 0, 1],
        "is_convertible": [1, 0, 1],
        "is_forced_conversion": [0, 0, 1],
        "forced_conversion_price": [10.0, np.nan, 8.0],
        "plan_progress": ["方案实施", "证监会批准", "方案实施"],
        "actual_issue_volume": [10000.0, 20000.0, 5000.0],  # 万股
        "actual_raising_amount": [1000000, 2000000, 500000],  # 万元
    })


def _mock_dividend() -> pd.DataFrame:
    """分红记录：宁行优01 每股分红 5.5 元（55000 万 / 10000 万股）；农行优1 无分红。"""
    return pd.DataFrame({
        "symbol": ["140001.SZ", "140001.SZ"],
        "dividend_date": ["20260110", "20260115"],
        "coupon_dividend_rate": [5.0, 5.5],
        "dividend_pre_tax": [5.0, 5.5],
        "total_dividend_amount": [50000.0, 55000.0],  # 万元
    })


def _mock_data() -> PreferredStockData:
    return PreferredStockData(
        detail=_mock_detail(),
        placement=pd.DataFrame(),
        rating=pd.DataFrame(),
        shares=pd.DataFrame(),
        trading=pd.DataFrame(),
        dividend=_mock_dividend(),
        credit_rating=pd.DataFrame(),
    )


# ── 测试用例 ──────────────────────────────────────────────


def test_01_ddm_metrics():
    """DDM：每股分红 / DDM 股息率 / 内在价值 / 与票面股息率差异。"""
    print("\n📌 测试 1: DDM 估值")
    d = _mock_detail()
    div = _mock_dividend()
    out = _compute_ddm_metrics(d, div)

    # 宁行优01：最近分红 55000 万 / 10000 万股 = 5.5 元/股
    row = out[out["symbol"] == "140001.SZ"].iloc[0]
    assert_eq(row["div_per_share"], 5.5, "宁行优01 每股分红 = 5.5 元", tol=1e-9)
    assert_eq(row["ddm_yield"], 5.5, "DDM 股息率 = 5.5%（面值 100）", tol=1e-9)
    expected_value = 5.5 / DDM_REQUIRED_RETURN
    assert_eq(row["ddm_value"], expected_value, f"内在价值 = 5.5/要求回报率 = {expected_value:.2f}", tol=1e-6)
    assert_eq(row["yield_diff"], 5.5 - 5.0, "DDM vs 票面差值 = +0.5 百分点", tol=1e-9)

    # 农行优1：无分红 → NaN
    row2 = out[out["symbol"] == "360001.SH"].iloc[0]
    assert_true(pd.isna(row2["div_per_share"]), "无分红记录 → 每股分红 NaN")
    assert_true(pd.isna(row2["ddm_yield"]), "无分红记录 → DDM 股息率 NaN")
    assert_true(pd.isna(row2["ddm_value"]), "无分红记录 → 内在价值 NaN")


def test_02_accumulation_classification():
    """累积/非累积区分。"""
    print("\n📌 测试 2: 累积/非累积")
    d = _mock_detail()
    labels = classify_accumulation(d)
    expected = ["累积", "非累积", "累积"]
    assert_eq(list(labels), expected, "累积/非累积标注正确")

    # 字段缺失 → 未知
    d2 = d.drop(columns=["is_accumulated"])
    labels2 = classify_accumulation(d2)
    assert_eq(set(labels2), {"未知"}, "字段缺失 → 全部'未知'")


def test_03_at1_conversion():
    """AT1 转股稀释：风险档位（两档）+ 潜在转股股数。"""
    print("\n📌 测试 3: AT1 转股稀释")
    d = _mock_detail()
    out = _compute_at1_risk(d)

    # 宁行优01：可转股 → 可转股档
    r1 = out[out["symbol"] == "140001.SZ"].iloc[0]
    assert_eq(r1["at1_risk"], AT1_RISK_MED, "宁行优01 → 可转股")
    # 潜在转股 = 10000 万股 × 100 / 10 = 100000 万股
    assert_eq(r1["conversion_shares"], 100000.0, "潜在转股 = 10000×100/10 = 10 亿股", tol=1e-6)

    # 农行优1：不可转股 → 低
    r2 = out[out["symbol"] == "360001.SH"].iloc[0]
    assert_eq(r2["at1_risk"], AT1_RISK_LOW, "农行优1 → 不可转股")
    assert_true(pd.isna(r2["conversion_shares"]), "不可转股 → 潜在转股 NaN")

    # 浦发优2：可转股（数据源 is_forced_conversion 与 is_convertible 同源，不单列强制转股）
    r3 = out[out["symbol"] == "360002.SH"].iloc[0]
    assert_eq(r3["at1_risk"], AT1_RISK_MED, "浦发优2 → 可转股（同源字段不区分强制转股）")
    # 潜在转股 = 5000 万股 × 100 / 8 = 62500 万股
    assert_eq(r3["conversion_shares"], 62500.0, "潜在转股 = 5000×100/8 = 6.25 亿股", tol=1e-6)


def test_04_process_data_integration():
    """process_data 集成：全部增强列齐备。"""
    print("\n📌 测试 4: process_data 集成")
    data = _mock_data()
    out = process_data(data).detail

    for col in ["issuer", "scale_bin", "is_issued", "is_accumulated",
                "is_convertible", "is_forced_conversion", "forced_conversion_price",
                "div_per_share", "ddm_yield", "ddm_value", "at1_risk", "conversion_shares"]:
        assert_true(col in out.columns, f"增强列 {col} 存在")

    # 主体简称提取
    assert_eq(list(out["issuer"]), ["宁行", "农行", "浦发"], "发行主体简称提取正确")

    # 发行状态
    assert_eq(list(out["is_issued"]), [True, True, True], "全部已发行")


def test_05_missing_field_tolerance():
    """缺失字段容错：空 dividend / 缺条款列不应崩溃。"""
    print("\n📌 测试 5: 缺失字段容错")
    # 空 dividend
    d = _mock_detail()
    out = _compute_ddm_metrics(d, pd.DataFrame())
    assert_true(out["ddm_value"].isna().all(), "空分红表 → 全部 NaN，不崩溃")

    # 条款字段全部缺失
    d2 = _mock_detail().drop(columns=["is_accumulated", "is_convertible", "is_forced_conversion", "forced_conversion_price"])
    out2 = _compute_at1_risk(d2)
    assert_true(out2["at1_risk"].eq("未知").all(), "条款字段缺失 → 风险'未知'，不崩溃")

    # 空 detail
    data = PreferredStockData(
        detail=pd.DataFrame(), placement=pd.DataFrame(), rating=pd.DataFrame(),
        shares=pd.DataFrame(), trading=pd.DataFrame(), dividend=pd.DataFrame(),
        credit_rating=pd.DataFrame(),
    )
    out3 = process_data(data)
    assert_true(out3.detail.empty, "空 detail → process_data 不崩溃")


def test_06_fetch_warnings():
    """静默失败修复：失败/空数据必须记录告警。"""
    print("\n📌 测试 6: 数据获取告警")


    def _boom(**kwargs):
        raise RuntimeError("connection refused")

    def _empty(**kwargs):
        return pd.DataFrame()

    def _ok(**kwargs):
        return pd.DataFrame({"a": [1]})

    w1 = []
    r1 = _fetch_or_empty(_boom, w1, "api_bad")
    assert_true(r1.empty, "失败接口返回空表")
    assert_eq(len(w1), 1, "失败记录 1 条告警")
    assert_true("api_bad" in w1[0], "告警包含接口名")

    w2 = []
    r2 = _fetch_or_empty(_empty, w2, "api_empty")
    assert_true(r2.empty, "空数据返回空表")
    assert_eq(len(w2), 1, "空数据记录 1 条告警")

    w3 = []
    r3 = _fetch_or_empty(_ok, w3, "api_ok")
    assert_eq(len(r3), 1, "正常接口返回数据")
    assert_eq(len(w3), 0, "正常接口无告警")

def test_07_dividend_ordering():
    """分红记录非升序/含NaN日期时，必须取到有日期的最新一笔（真实数据场景）。"""
    print("\n📌 测试 7: 分红排序取最新（非升序+NaN 日期）")
    d = _mock_detail()
    # 非升序 + NaN 日期混入：正确应取 20260115(55000万/10000万股=5.5元)，而不是 NaN 行(99000万)
    div = pd.DataFrame({
        "symbol": ["140001.SZ", "140001.SZ", "140001.SZ"],
        "dividend_date": ["20260115", "20250101", None],
        "total_dividend_amount": [55000.0, 30000.0, 99000.0],
    })
    out = _compute_ddm_metrics(d, div)
    row = out[out["symbol"] == "140001.SZ"].iloc[0]
    assert_eq(row["div_per_share"], 5.5, "取最新有效日期分红 5.5 元（非 NaN 行）", tol=1e-9)

    # 全为 NaN 日期 → 不崩溃，每股分红 NaN
    div2 = pd.DataFrame({
        "symbol": ["140001.SZ"], "dividend_date": [None],
        "total_dividend_amount": [99000.0],
    })
    out2 = _compute_ddm_metrics(d, div2)
    row2 = out2[out2["symbol"] == "140001.SZ"].iloc[0]
    assert_true(pd.isna(row2["div_per_share"]), "全部 NaN 日期 → 每股分红 NaN，不崩溃")

# ── 主入口 ────────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 60)
    print("preferred_stock_monitor 单元测试（纯本地 mock）")
    print("=" * 60)
    print()

    test_01_ddm_metrics()
    test_02_accumulation_classification()
    test_03_at1_conversion()
    test_04_process_data_integration()
    test_05_missing_field_tolerance()
    test_06_fetch_warnings()
    test_07_dividend_ordering()

    print("\n" + "=" * 60)
    print(f"  总计: {passed + failed} 断言")
    print(f"  通过: {passed}")
    print(f"  失败: {failed}")
    print("=" * 60)
    if failed:
        sys.exit(1)
    print("🎉 全部通过!")

