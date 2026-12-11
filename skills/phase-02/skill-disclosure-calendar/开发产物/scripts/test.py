# -*- coding: utf-8 -*-
"""披露日历 - 全离线自测（≥22 用例，对标 placard 密度）"""

from __future__ import annotations

import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build as B  # noqa: E402
import calendar_logic as CL  # noqa: E402
import render as R  # noqa: E402


def _frames() -> dict:
    disclosure = pd.DataFrame(
        [
            {
                "symbol": "000001.SZ",
                "name": "平安银行",
                "end_date": "20231231",
                "expected_disclosure_date": "20240315",
                "actual_disclosure_date": "20240315",
                "first_change_date": None,
                "second_change_date": None,
                "third_change_date": None,
                "first_publish_date": "20231229",
                "latest_predisclosure_date": "20231229",
            },
            {
                "symbol": "000002.SZ",
                "name": "万科A",
                "end_date": "20231231",
                "expected_disclosure_date": "20240328",
                "actual_disclosure_date": "20240402",
                "first_change_date": "20240320",
                "second_change_date": None,
                "third_change_date": None,
                "first_publish_date": "20240110",
                "latest_predisclosure_date": "20240110",
            },
            {
                "symbol": "300412.SZ",
                "name": "迦南科技",
                "end_date": "20241231",
                "expected_disclosure_date": "20250420",
                "actual_disclosure_date": "20250418",
                "first_change_date": None,
                "second_change_date": None,
                "third_change_date": None,
                "first_publish_date": "20250110",
                "latest_predisclosure_date": "20250110",
            },
            {
                "symbol": "000596.SZ",
                "name": "古井贡酒",
                "end_date": "20241231",
                "expected_disclosure_date": "20250429",
                "actual_disclosure_date": "20250429",
                "first_change_date": None,
                "second_change_date": None,
                "third_change_date": None,
                "first_publish_date": "20250110",
                "latest_predisclosure_date": "20250110",
            },
        ]
    )
    forecast = pd.DataFrame(
        [
            {
                "symbol": "000002.SZ",
                "info_date": "20240115",
                "end_date": "20231231",
                "forecast_type": "预减",
                "forecast_np_floor": 1e9,
                "forecast_np_ceiling": 1.2e9,
            },
            {
                "symbol": "300412.SZ",
                "info_date": "20250120",
                "end_date": "20241231",
                "forecast_type": "预盈",
                "forecast_np_floor": 3.4e7,
                "forecast_np_ceiling": 4.4e7,
            },
            {
                "symbol": "000596.SZ",
                "info_date": "20250115",
                "end_date": "20241231",
                "forecast_type": "经营计划",
                "forecast_np_floor": 7.95e9,
                "forecast_np_ceiling": 7.95e9,
            },
        ]
    )
    performance = pd.DataFrame(
        [
            {
                "symbol": "000002.SZ",
                "info_date": "20240402",
                "end_date": "20231231",
                "net_profit_parent": 0.8e9,
            },
            {
                "symbol": "000001.SZ",
                "info_date": "20240315",
                "end_date": "20231231",
                "net_profit_parent": 4e10,
            },
            {
                "symbol": "300412.SZ",
                "info_date": "20250418",
                "end_date": "20241231",
                "net_profit_parent": 3.617e7,
            },
            {
                "symbol": "000596.SZ",
                "info_date": "20250429",
                "end_date": "20241231",
                "net_profit_parent": 5.51391792663e9,
            },
        ]
    )
    return {"disclosure": disclosure, "forecast": forecast, "performance": performance}


def test_validate_ok():
    B.validate_input({"start_date": "20250101", "end_date": "20250630"})
    print("✅ test_validate_ok（合法 YYYYMMDD 窗通过）")


def test_validate_missing():
    try:
        B.validate_input({})
        raise AssertionError("应失败")
    except ValueError:
        pass
    print("✅ test_validate_missing（缺 start/end 抛 ValueError）")


def test_validate_bad_type():
    try:
        B.validate_input(["x"])
        raise AssertionError("应失败")
    except TypeError:
        pass
    print("✅ test_validate_bad_type（非 dict 抛 TypeError）")


def test_validate_bad_date_order():
    try:
        B.validate_input({"start_date": "20250630", "end_date": "20250101"})
        raise AssertionError("应失败")
    except ValueError:
        pass
    print("✅ test_validate_bad_date_order（start>end 拒绝）")


def test_validate_bad_date_format():
    try:
        B.validate_input({"start_date": "2025-01-01", "end_date": "20250630"})
        raise AssertionError("应失败")
    except ValueError:
        pass
    print("✅ test_validate_bad_date_format（非 8 位日期拒绝）")


def test_disclosure_status_matrix():
    assert CL.disclosure_status(0, 0) == "on_time"
    assert CL.disclosure_status(-2, 0) == "on_time"
    assert CL.disclosure_status(3, 1) == "delayed"
    assert CL.disclosure_status(0, 1) == "rescheduled"
    assert CL.disclosure_status(float("nan"), 0) == "unknown"
    print("✅ test_disclosure_status_matrix（延期/改期/准时/未知四态）")


def test_consistency_earnings_range():
    assert CL.consistency_status(True, True, 1.0, 2.0, 1.5) == "within_range"
    assert CL.consistency_status(True, True, 1.0, 2.0, 3.0) == "outside_range"
    lo, hi = 2.0, 1.0
    assert CL.consistency_status(True, True, lo, hi, 1.5) == "within_range"
    print("✅ test_consistency_earnings_range（双侧闭区间 + 上下限颠倒自动交换）")


def test_consistency_single_bound_band():
    assert CL.consistency_status(True, True, 100.0, float("nan"), 105.0) == "within_range"
    assert CL.consistency_status(True, True, 100.0, float("nan"), 130.0) == "outside_range"
    assert CL.consistency_status(True, True, float("nan"), 200.0, 180.0) == "within_range"
    print("✅ test_consistency_single_bound_band（单边预告 ±10% 容忍带）")


def test_consistency_sparse_modes():
    assert CL.consistency_status(False, False, float("nan"), float("nan"), float("nan")) == "no_forecast_no_performance"
    assert CL.consistency_status(True, False, 1.0, 2.0, float("nan")) == "forecast_only"
    assert CL.consistency_status(False, True, float("nan"), float("nan"), 1.0) == "performance_only"
    print("✅ test_consistency_sparse_modes（无预告/仅预告/仅快报三态）")


def test_consistency_actual_or_range_missing():
    assert CL.consistency_status(True, True, 1.0, 2.0, float("nan")) == "actual_missing"
    assert CL.consistency_status(True, True, float("nan"), float("nan"), 1.0) == "forecast_range_missing"
    print("✅ test_consistency_actual_or_range_missing（实际缺失 / 区间缺失）")


def test_plan_not_earnings_outside():
    """经营计划偏离不得标 outside_range。"""
    st = CL.consistency_status(
        True, True, 7.95e9, 7.95e9, 5.51e9, forecast_type="经营计划"
    )
    assert st == "plan_deviation", st
    assert st != "outside_range"
    st2 = CL.consistency_status(True, True, 7.95e9, 7.95e9, 7.95e9, forecast_type="经营计划")
    assert st2 == "plan_within"
    print("✅ test_plan_not_earnings_outside（经营计划 → plan_deviation/plan_within，≠ outside_range）")


def test_plan_deviation_is_watch_not_attention():
    assert CL.result_value("on_time", "plan_deviation") == "watch"
    assert CL.result_value("on_time", "outside_range") == "attention"
    assert CL.result_value("delayed", "plan_deviation") == "attention"
    out = CL.assemble(_frames(), update_time="2026-07-31 00:00:00")
    gj = out[out["symbol"].eq("000596.SZ")].iloc[0]
    assert gj["consistency_status"] == "plan_deviation"
    assert gj["result_value"] == "watch"
    print("✅ test_plan_deviation_is_watch_not_attention（古井贡酒：plan_deviation → watch）")


def test_dedupe_forecast_keeps_latest():
    frames = _frames()
    frames["forecast"] = pd.concat(
        [
            frames["forecast"],
            pd.DataFrame(
                [
                    {
                        "symbol": "300412.SZ",
                        "info_date": "20250201",
                        "end_date": "20241231",
                        "forecast_type": "预盈",
                        "forecast_np_floor": 1.0,
                        "forecast_np_ceiling": 2.0,
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    out = CL.assemble(frames, update_time="2026-07-31 00:00:00")
    row = out[out["symbol"].eq("300412.SZ")].iloc[0]
    assert row["forecast_np_floor"] == 1.0
    print("✅ test_dedupe_forecast_keeps_latest（同报告期保留最新 info_date）")


def test_dedupe_performance_keeps_latest():
    frames = _frames()
    frames["performance"] = pd.concat(
        [
            frames["performance"],
            pd.DataFrame(
                [
                    {
                        "symbol": "300412.SZ",
                        "info_date": "20250420",
                        "end_date": "20241231",
                        "net_profit_parent": 9.9e7,
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    out = CL.assemble(frames, update_time="2026-07-31 00:00:00")
    row = out[out["symbol"].eq("300412.SZ")].iloc[0]
    assert row["actual_net_profit_parent"] == 9.9e7
    print("✅ test_dedupe_performance_keeps_latest（快报同报告期保留最新 info_date）")


def test_empty_aux_frames():
    frames = _frames()
    frames["forecast"] = pd.DataFrame()
    frames["performance"] = pd.DataFrame()
    out = CL.assemble(frames, update_time="2026-07-31 00:00:00")
    assert len(out) == 4
    assert set(out["consistency_status"]) == {"no_forecast_no_performance"}
    print("✅ test_empty_aux_frames（空预告/快报帧仍产出披露日历行）")


def test_assemble_contract():
    out = CL.assemble(_frames(), update_time="2026-07-31 00:00:00")
    assert out["build_id"].eq(CL.BUILD_ID).all()
    assert out["data_version"].eq(CL.DATA_VERSION).all()
    assert out["target_id"].is_unique
    assert set(CL.OUTPUT_COLUMNS).issubset(out.columns)
    assert "delayed" in set(out["disclosure_status"])
    assert "outside_range" in set(out["consistency_status"]) or "plan_deviation" in set(out["consistency_status"])
    for s in out["result_json"]:
        json.loads(s)
    print("✅ test_assemble_contract / schema（主键唯一、列齐全、result_json 可解析）")


def test_assemble_result_value_rules():
    out = CL.assemble(_frames(), update_time="2026-07-31 00:00:00")
    row = out[out["symbol"].eq("000002.SZ")].iloc[0]
    assert row["result_value"] == "attention"
    row2 = out[out["symbol"].eq("300412.SZ")].iloc[0]
    assert row2["consistency_status"] == "within_range"
    assert row2["result_value"] == "normal"
    print("✅ test_assemble_result_value_rules（延期/偏离→attention，区间内→normal）")


def test_is_business_plan_helper():
    assert CL.is_business_plan("经营计划")
    assert CL.is_business_plan("年度经营计划")
    assert not CL.is_business_plan("预盈")
    assert not CL.is_business_plan(None)
    print("✅ test_is_business_plan_helper（forecast_type 含经营计划识别）")


def test_remap_plan_consistency():
    assert CL.remap_plan_consistency("outside_range", "经营计划") == "plan_deviation"
    assert CL.remap_plan_consistency("within_range", "经营计划") == "plan_within"
    assert CL.remap_plan_consistency("outside_range", "预减") == "outside_range"
    print("✅ test_remap_plan_consistency（parquet 就地修正映射）")


def test_summarize_keys():
    out = CL.assemble(_frames(), update_time="2026-07-31 00:00:00")
    s = CL.summarize(out)
    assert s["n_records"] == 4
    assert "disclosure_status" in s and "consistency_status" in s
    print("✅ test_summarize_keys（summary 含分布统计）")


def test_run_offline():
    res = B.run(
        {"start_date": "20250101", "end_date": "20250630"},
        config={"write": False, "frames": _frames(), "update_time": "2026-07-31 00:00:00"},
    )
    assert res["summary"]["n_records"] == 4
    assert "attention" in res["summary"]["result_value"]
    assert res["output_path"] is None
    print("✅ test_run_offline（frames= 离线注入 run 通路）")


def test_render_html_contains_chinese():
    out = CL.assemble(_frames(), update_time="2026-07-31 00:00:00")
    s = CL.summarize(out)
    tmp = Path(__file__).resolve().parent / "_test_board.html"
    R.render_html(out, s, tmp)
    html = tmp.read_text(encoding="utf-8")
    assert "披露日历" in html
    assert "经营计划偏离" in html or "plan_deviation" in html
    assert CL.DATA_VERSION in html
    tmp.unlink(missing_ok=True)
    print("✅ test_render_html_contains_chinese（HTML 含中文标签与版本号）")


def test_patch_production_synthetic(tmp_path: Path | None = None):
    """合成 v1 口径 parquet，验证 patch 修正经营计划。"""
    root = tmp_path or Path(__file__).resolve().parents[2] / "生产产物"
    root.mkdir(parents=True, exist_ok=True)
    out = CL.assemble(_frames(), update_time="2026-07-31 00:00:00")
    bad = out.copy()
    mask = bad["symbol"].eq("000596.SZ")
    bad.loc[mask, "consistency_status"] = "outside_range"
    bad.loc[mask, "result_value"] = "attention"
    bad.loc[mask, "data_version"] = "disclosure-calendar-v1"
    pq = root / "_patch_test.parquet"
    bad.to_parquet(pq, index=False)
    info = B.patch_production_parquet(pq, write=True)
    fixed = pd.read_parquet(pq)
    row = fixed[fixed["symbol"].eq("000596.SZ")].iloc[0]
    assert row["consistency_status"] == "plan_deviation"
    assert row["result_value"] == "watch"
    assert row["data_version"] == CL.DATA_VERSION
    if pq.name == "_patch_test.parquet":
        pq.unlink(missing_ok=True)
    print(f"✅ test_patch_production_synthetic（修正 {info['patched']} 条 plan 口径）")


def test_production_parquet_if_present():
    root = Path(__file__).resolve().parents[2]
    pq = root / "生产产物" / "数据库.parquet"
    if not pq.exists():
        print("SKIP test_production_parquet_if_present (no parquet)")
        return
    df = pd.read_parquet(pq)
    assert len(df) > 0
    assert df["target_id"].is_unique
    assert set(CL.OUTPUT_COLUMNS).issubset(df.columns)
    assert df["build_id"].eq(CL.BUILD_ID).all()
    assert df["data_version"].eq(CL.DATA_VERSION).all()
    plan_bad = df[
        df["forecast_type"].astype(str).str.contains("经营计划", na=False)
        & df["consistency_status"].isin(["outside_range", "within_range"])
    ]
    assert len(plan_bad) == 0, f"经营计划仍标 earnings 区间: {len(plan_bad)}"
    print(f"✅ test_production_parquet_if_present（{len(df)} 行，plan 口径已对齐）")


def main():
    tests = [
        test_validate_ok,
        test_validate_missing,
        test_validate_bad_type,
        test_validate_bad_date_order,
        test_validate_bad_date_format,
        test_disclosure_status_matrix,
        test_consistency_earnings_range,
        test_consistency_single_bound_band,
        test_consistency_sparse_modes,
        test_consistency_actual_or_range_missing,
        test_plan_not_earnings_outside,
        test_plan_deviation_is_watch_not_attention,
        test_dedupe_forecast_keeps_latest,
        test_dedupe_performance_keeps_latest,
        test_empty_aux_frames,
        test_assemble_contract,
        test_assemble_result_value_rules,
        test_is_business_plan_helper,
        test_remap_plan_consistency,
        test_summarize_keys,
        test_run_offline,
        test_render_html_contains_chinese,
        test_patch_production_synthetic,
        test_production_parquet_if_present,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    passed = len(tests) - failed
    print(f"\n{passed}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
