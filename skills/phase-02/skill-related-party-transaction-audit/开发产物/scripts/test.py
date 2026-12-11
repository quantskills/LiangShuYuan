# -*- coding: utf-8 -*-
"""关联交易审计 - 离线测试（get_stock_rela_party_trans 口径）"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import run, validate_input  # noqa: E402
from datasource import normalize_rela_party_trans  # noqa: E402
from render import render_html, risk_display_label  # noqa: E402
from risk import (  # noqa: E402
    BUILD_ID,
    DATA_VERSION,
    HIGH_AMOUNT_YUAN,
    MEDIUM_AMOUNT_YUAN,
    OUTPUT_COLUMNS,
    build_result,
    classify_risk,
    summarize,
)


def _native_raw() -> pd.DataFrame:
    """合成正式接口形状（amount=万元）。"""
    return pd.DataFrame(
        [
            {
                "symbol": "000001.SZ",
                "info_date": "20240123",
                "name": "平安银行",
                "introduction": "与平安人寿开展保险兼业代理，交易金额人民币30亿元。",
                "relation": "同一控股公司",
                "party_name": "中国平安人寿保险股份有限公司",
                "is_control": "否",
                "amount": 300000.0,  # 万元 = 30 亿
                "currency": "CNY",
                "pricing_basis": "商业原则",
                "trading_method": "开展保险兼业代理业务",
                "pay_type": "现金",
                "begin_date": None,
                "end_date": None,
            },
            {
                "symbol": "600000.SH",
                "info_date": "20240201",
                "name": "浦发银行",
                "introduction": "小额关联采购",
                "relation": "公司其它关联方",
                "party_name": "某关联供应商",
                "is_control": "否",
                "amount": 500.0,  # 万元 = 500 万
                "currency": "CNY",
                "pricing_basis": "",
                "trading_method": "采购商品",
                "pay_type": "现金",
                "begin_date": None,
                "end_date": None,
            },
            {
                "symbol": "002047.SZ",
                "info_date": "20240301",
                "name": "宝鹰股份",
                "introduction": "向控股股东提供担保",
                "relation": "控股股东,实际控制人",
                "party_name": "某控股股东",
                "is_control": "是",
                "amount": 5000.0,  # 万元 = 5e7 元 = 5 千万 → 控制+≥3千万 → high
                "currency": "CNY",
                "pricing_basis": "",
                "trading_method": "担保",
                "pay_type": "其他",
                "begin_date": None,
                "end_date": None,
            },
            {
                "symbol": "300001.SZ",
                "info_date": "20240401",
                "name": "测试金额缺失",
                "introduction": "金额未披露",
                "relation": "联营企业",
                "party_name": "某联营",
                "is_control": "否",
                "amount": None,
                "currency": "CNY",
                "pricing_basis": "",
                "trading_method": "共同投资",
                "pay_type": "股权",
                "begin_date": None,
                "end_date": None,
            },
        ]
    )


def _row(**kwargs) -> pd.Series:
    base = {
        "amount_yuan": 0.0,
        "amount_wan": 0.0,
        "relation": "",
        "is_control": "否",
        "trading_method": "",
    }
    base.update(kwargs)
    return pd.Series(base)


def test_validate_ok():
    validate_input({"start_date": "20240101", "end_date": "20240630"})
    print("✅ test_validate_ok")


def test_validate_missing():
    try:
        validate_input({"start_date": "20240101"})
        raise AssertionError("应报错")
    except ValueError:
        print("✅ test_validate_missing")


def test_validate_bad_type():
    try:
        validate_input(["x"])
        raise AssertionError("应报错")
    except TypeError:
        print("✅ test_validate_bad_type")


def test_validate_bad_order():
    try:
        validate_input({"start_date": "20240630", "end_date": "20240101"})
        raise AssertionError("应报错")
    except ValueError:
        print("✅ test_validate_bad_order")


def test_normalize_amount_wan_to_yuan():
    """【核心口径】源 amount=万元；300000 万元 = 30 亿元。"""
    out = normalize_rela_party_trans(_native_raw())
    ping = out[out.symbol.eq("000001.SZ")].iloc[0]
    assert abs(ping["amount_wan"] - 300000.0) < 1e-6
    assert abs(ping["amount_yuan"] - 3e9) < 1e-3
    assert "tx_uid" in out.columns and out["tx_uid"].is_unique
    print("✅ test_normalize_amount_wan_to_yuan（30亿元=300000万元）")


def test_reject_material_contract_mode():
    """【口径陷阱】不再允许重大合同回退 mode。"""
    try:
        from datasource import normalize_contracts

        normalize_contracts(_native_raw(), "material_contract")
        raise AssertionError("应拒绝 material_contract")
    except ValueError as exc:
        assert "废弃" in str(exc) or "rela_party" in str(exc)
        print("✅ test_reject_material_contract_mode")


def test_classify_high_by_100m():
    level, flags = classify_risk(_row(amount_yuan=HIGH_AMOUNT_YUAN, relation="公司其它关联方"))
    assert level == "high" and "amount_ge_100m" in flags
    print("✅ test_classify_high_by_100m")


def test_classify_medium_by_30m():
    level, flags = classify_risk(_row(amount_yuan=MEDIUM_AMOUNT_YUAN, relation="公司其它关联方"))
    assert level == "medium" and "amount_ge_30m" in flags
    print("✅ test_classify_medium_by_30m")


def test_classify_control_boosts_high():
    """控制关系 + ≥3千万 → high（不是仅 medium）。"""
    level, flags = classify_risk(
        _row(amount_yuan=5e7, relation="控股股东,实际控制人", is_control="是", trading_method="担保")
    )
    assert level == "high"
    assert "control_relation" in flags and "is_control" in flags and "credit_like" in flags
    print("✅ test_classify_control_boosts_high")


def test_classify_control_without_amount_medium():
    level, flags = classify_risk(_row(amount_yuan=0, relation="控股股东", is_control="是"))
    assert level == "medium"
    assert "amount_missing" in flags
    print("✅ test_classify_control_without_amount_medium")


def test_classify_small_named_low():
    level, flags = classify_risk(_row(amount_yuan=5e6, relation="公司其它关联方"))
    assert level == "low"
    assert "named_relation" in flags
    print("✅ test_classify_small_named_low")


def test_classify_credit_like_medium():
    level, flags = classify_risk(_row(amount_yuan=1e6, relation="联营企业", trading_method="担保"))
    assert level == "medium" and "credit_like" in flags
    print("✅ test_classify_credit_like_medium")


def test_build_result_contract():
    raw = normalize_rela_party_trans(_native_raw())
    out = build_result(raw, update_time="2026-08-07 00:00:00")
    assert out["build_id"].eq(BUILD_ID).all()
    assert out["data_version"].eq(DATA_VERSION).all()
    assert out["target_id"].is_unique
    assert set(OUTPUT_COLUMNS).issubset(out.columns)
    assert "party_name" in out.columns and "amount_wan" in out.columns
    assert "is_related_party_transaction" not in out.columns
    for s in out["result_json"]:
        obj = json.loads(s)
        assert obj["api"] == "get_stock_rela_party_trans"
    print("✅ test_build_result_contract")


def test_build_ping_an_is_high():
    raw = normalize_rela_party_trans(_native_raw())
    out = build_result(raw, update_time="2026-08-07 00:00:00")
    row = out[out.symbol.eq("000001.SZ")].iloc[0]
    assert row["risk_level"] == "high"
    assert abs(row["amount_yuan"] - 3e9) < 1
    print("✅ test_build_ping_an_is_high")


def test_build_control_guarantee_high():
    raw = normalize_rela_party_trans(_native_raw())
    out = build_result(raw, update_time="2026-08-07 00:00:00")
    row = out[out.symbol.eq("002047.SZ")].iloc[0]
    assert row["risk_level"] == "high"
    print("✅ test_build_control_guarantee_high")


def test_build_dedupe():
    raw = normalize_rela_party_trans(_native_raw())
    raw = pd.concat([raw, raw.iloc[[0]]], ignore_index=True)
    # 相同内容同 tx_uid → build 后应去重
    out = build_result(raw, update_time="2026-08-07 00:00:00")
    assert out["target_id"].is_unique
    print("✅ test_build_dedupe")


def test_summarize_keys():
    raw = normalize_rela_party_trans(_native_raw())
    out = build_result(raw, update_time="2026-08-07 00:00:00")
    s = summarize(out)
    assert s["n_records"] == 4
    assert s["api"] == "get_stock_rela_party_trans"
    assert "high" in s["risk_counts"]
    print("✅ test_summarize_keys")


def test_run_offline():
    res = run(
        {"start_date": "20240101", "end_date": "20240630"},
        config={
            "write": False,
            "raw_df": _native_raw(),
            "mode": "rela_party_trans",
            "update_time": "2026-08-07 00:00:00",
        },
    )
    assert res["summary"]["n_records"] == 4
    assert res["summary"]["api_mode"] == "rela_party_trans"
    print("✅ test_run_offline")


def test_render_chinese():
    raw = normalize_rela_party_trans(_native_raw())
    out = build_result(raw, update_time="2026-08-07 00:00:00")
    s = summarize(out)
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "t.html"
        render_html(out, s, path)
        html = path.read_text(encoding="utf-8")
        assert "高风险" in html and "get_stock_rela_party_trans" in html
        assert "万元" in html
    assert "控制" in risk_display_label("high", "is_control|control_relation")
    print("✅ test_render_chinese")


def test_empty_normalize():
    assert normalize_rela_party_trans(pd.DataFrame()).empty
    print("✅ test_empty_normalize")


def test_production_parquet_if_present():
    root = Path(__file__).resolve().parents[2]
    pq = root / "生产产物" / "数据库.parquet"
    if not pq.exists():
        print("SKIP test_production_parquet_if_present")
        return
    df = pd.read_parquet(pq)
    if DATA_VERSION not in set(df.get("data_version", pd.Series(dtype=str))):
        print("SKIP test_production_parquet_if_present (旧版本，待 rebuild)")
        return
    assert len(df) > 0
    assert df["target_id"].is_unique
    assert "party_name" in df.columns
    assert "is_related_party_transaction" not in df.columns
    print(f"✅ test_production_parquet_if_present rows={len(df)}")


def test_no_legacy_columns_in_output():
    raw = normalize_rela_party_trans(_native_raw())
    out = build_result(raw, update_time="2026-08-07 00:00:00")
    for c in ("max_contract_amount", "contract_party_b", "is_related_party_transaction", "info_id"):
        assert c not in out.columns
    print("✅ test_no_legacy_columns_in_output")


def main():
    tests = [
        test_validate_ok,
        test_validate_missing,
        test_validate_bad_type,
        test_validate_bad_order,
        test_normalize_amount_wan_to_yuan,
        test_reject_material_contract_mode,
        test_classify_high_by_100m,
        test_classify_medium_by_30m,
        test_classify_control_boosts_high,
        test_classify_control_without_amount_medium,
        test_classify_small_named_low,
        test_classify_credit_like_medium,
        test_build_result_contract,
        test_build_ping_an_is_high,
        test_build_control_guarantee_high,
        test_build_dedupe,
        test_summarize_keys,
        test_run_offline,
        test_render_chinese,
        test_empty_normalize,
        test_production_parquet_if_present,
        test_no_legacy_columns_in_output,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
