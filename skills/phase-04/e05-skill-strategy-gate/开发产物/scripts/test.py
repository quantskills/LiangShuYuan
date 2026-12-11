# -*- coding: utf-8 -*-
"""策略放行协议 - 离线测试（检出率/误伤率/复检闭环/三态合并/输入校验/生产 schema）"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import datasource as DS  # noqa: E402
import gate as G  # noqa: E402
from build import BUILD_ID, DATA_VERSION, OUTPUT_COLUMNS, run, validate_input  # noqa: E402
from render import render_html  # noqa: E402


# ---------- 冻结基线核心指标 ----------

def test_recall_100():
    """缺陷检出率 6/6 = 100%。"""
    det = sum(1 for d in G.DEFECTS if G.gate(d)[0] == "reject")
    assert det == len(G.DEFECTS) == 6, f"缺陷检出率 {det}/{len(G.DEFECTS)}"


def test_false_positive_0():
    """误伤率 0/4 = 0%。"""
    fp = sum(1 for n in G.NORMALS if G.gate(n)[0] != "pass")
    assert fp == 0, f"误伤 {fp}/{len(G.NORMALS)}"


def test_no_missed_defects():
    """漏报（假阴性）0/4 = 0%：边界/临界缺陷不应被误放行。"""
    missed = sum(1 for d in G.EDGE_DEFECTS if G.gate(d)[0] != "reject")
    assert missed == 0, f"漏报 {missed}/{len(G.EDGE_DEFECTS)}"


def test_edge_defect_hits_correct_rule():
    """边界缺陷命中正确的规则名（临界处不漏报且不张冠李戴）。"""
    expect = {
        "边界缺陷-统计临界": "统计不显著",
        "边界缺陷-成本临界": "忽略交易成本",
        "边界缺陷-过拟合临界": "过拟合",
        "边界缺陷-前视等价表述": "前视偏差",
    }
    for d in G.EDGE_DEFECTS:
        _, finds = G.gate(d)
        rules = [f["check"] for f in finds if f["status"] == "reject"]
        assert expect[d["name"]] in rules, f"{d['name']} 应命中 {expect[d['name']]}，实际 {rules}"


def test_repair_closed_loop():
    """修复后复检闭环：6 缺陷全拒 + 6 修复全放。"""
    for d, f in zip(G.DEFECTS, G.FIXED_CASES):
        assert G.gate(d)[0] == "reject", f"{d['name']} 应拒绝"
        assert G.gate(f)[0] == "pass", f"{f['name']} 应放行"


def test_defect_hits_correct_rule():
    """每个缺陷命中正确的规则（问题定位准确，不张冠李戴）。"""
    expect = {
        "缺陷1-前视偏差": "前视偏差",
        "缺陷2-统计不显著": "统计不显著",
        "缺陷3-忽略成本": "忽略交易成本",
        "缺陷4-过拟合": "过拟合",
        "缺陷5-幸存者偏差": "幸存者偏差",
        "缺陷6-数据泄漏": "数据泄漏",
    }
    for d in G.DEFECTS:
        _, finds = G.gate(d)
        rules = [f["check"] for f in finds if f["status"] == "reject"]
        assert expect[d["name"]] in rules, f"{d['name']} 应命中 {expect[d['name']]}，实际 {rules}"


# ---------- 三态合并逻辑 ----------

def test_gate_reject_if_any_defect():
    """任一检测命中缺陷 → 整体拒绝（哪怕其他维度全健康）。"""
    s = dict(G.NORMALS[0])
    s["name"] = "只有前视一个缺陷"
    s["signal_time"] = "T日收盘"
    s["trade_time"] = "T日收盘"
    s["price_used"] = "close"
    assert G.gate(s)[0] == "reject"


def test_gate_insufficient_when_missing_field():
    """字段缺失 → 证据不足，不误判为放行或拒绝。"""
    assert G.gate({"name": "缺字段"})[0] == "insufficient"


def test_gate_pass_when_all_healthy():
    """全健康 → 放行。"""
    assert G.gate(G.NORMALS[0])[0] == "pass"


# ---------- 单检测器回归 ----------

def test_check_lookahead_direct():
    s = {"signal_time": "T日", "trade_time": "T日", "price_used": "close"}
    assert G.check_lookahead(s)[0] == "reject"


def test_check_significance_direct():
    assert G.check_significance({"t_stat": 1.2, "p_value": 0.23})[0] == "reject"
    assert G.check_significance({"t_stat": 2.5, "p_value": 0.01})[0] == "pass"


def test_check_cost_direct():
    assert G.check_cost({"annual_excess": 0.05, "turnover": 50, "cost_per_side": 0.002})[0] == "reject"
    assert G.check_cost({"annual_excess": 0.20, "turnover": 3, "cost_per_side": 0.0015})[0] == "pass"


def test_check_overfit_direct():
    assert G.check_overfit({"in_sample": 0.45, "oos": -0.08})[0] == "reject"
    assert G.check_overfit({"in_sample": 0.25, "oos": 0.18})[0] == "pass"


def test_check_survivorship_direct():
    assert G.check_survivorship({"universe_has_delisted": False})[0] == "reject"
    assert G.check_survivorship({"universe_has_delisted": True})[0] == "pass"


def test_check_leakage_direct():
    assert G.check_leakage({"scaling": "full_sample"})[0] == "reject"
    assert G.check_leakage({"scaling": "rolling"})[0] == "pass"


# ---------- 反例回归（堵历史 bug：逻辑对、证据/边界错） ----------

def test_antitest_significance_evidence_consistent():
    """反例：t 不显著但 p 显著时，证据文案不得谎报 'p>0.05'。"""
    st, finds = G.gate({"signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
                        "t_stat": 1.2, "p_value": 0.01, "annual_excess": 0.20, "turnover": 2,
                        "cost_per_side": 0.0015, "in_sample": 0.20, "oos": 0.15,
                        "universe_has_delisted": True, "scaling": "rolling"})
    assert st == "reject"
    ev = [f["evidence"] for f in finds if f["check"] == "统计不显著"][0]
    assert "p=0.010 > 0.05" not in ev, f"证据不得谎报 p>0.05: {ev}"
    assert "t=1.20 < 1.96" in ev


def test_antitest_lookahead_signal_after_trade():
    """反例：信号时点晚于成交时点（纯未来函数）必须拒绝，不得放过。"""
    s = {"signal_time": "T+1日收盘", "trade_time": "T日开盘", "price_used": "open",
         "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.20, "turnover": 2,
         "cost_per_side": 0.0015, "in_sample": 0.20, "oos": 0.15,
         "universe_has_delisted": True, "scaling": "rolling"}
    st, finds = G.gate(s)
    assert st == "reject", "信号晚于成交必须拒绝"
    rules = [f["check"] for f in finds if f["status"] == "reject"]
    assert "前视偏差" in rules, f"应命中前视偏差，实际 {rules}"


def test_antitest_overfit_positive_oos_gap():
    """反例：样本外仍为正但落差 >30%，也应判过拟合（样本内高估）。"""
    s = {"signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
         "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.20, "turnover": 2,
         "cost_per_side": 0.0015, "in_sample": 0.45, "oos": 0.10,
         "universe_has_delisted": True, "scaling": "rolling"}
    st, finds = G.gate(s)
    assert st == "reject", "样本内 45% vs 样本外 10% 落差 35% 应判过拟合"
    rules = [f["check"] for f in finds if f["status"] == "reject"]
    assert "过拟合" in rules, f"应命中过拟合，实际 {rules}"


def test_real_case_reject():
    """真实回测案例：龙虎榜跟榜策略（前序作业已证伪 D 级）应被拒绝，命中统计不显著。"""
    st, finds = G.gate(G.REAL_CASES[0])
    assert st == "reject", f"真实证伪策略应被拒绝，实际 {st}"
    rules = [f["check"] for f in finds if f["status"] == "reject"]
    assert "统计不显著" in rules, f"应命中统计不显著，实际 {rules}"


# ---------- 输入校验 ----------

def test_validate_input_none():
    try:
        validate_input(None)
        raise AssertionError("None 应报错")
    except ValueError as exc:
        assert "None" in str(exc)


def test_validate_input_wrong_type():
    try:
        validate_input("not a strategy")
        raise AssertionError("错误类型应报错")
    except TypeError:
        pass


def test_validate_input_empty_list():
    try:
        validate_input([])
        raise AssertionError("空列表应报错")
    except ValueError as exc:
        assert "空" in str(exc)


def test_validate_strategy_missing_field():
    try:
        DS.validate_strategy({"name": "缺字段"})
        raise AssertionError("缺字段应报错")
    except ValueError as exc:
        assert "缺少必填" in str(exc)


def test_validate_strategy_wrong_type():
    bad = dict(G.NORMALS[0])
    bad["t_stat"] = "2.5"
    try:
        DS.validate_strategy(bad)
        raise AssertionError("类型错应报错")
    except TypeError:
        pass


def test_validate_strategy_p_range():
    bad = dict(G.NORMALS[0])
    bad["p_value"] = 1.5
    try:
        DS.validate_strategy(bad)
        raise AssertionError("p_value 越界应报错")
    except ValueError as exc:
        assert "p_value" in str(exc)


# ---------- 编排 run ----------

def test_run_default_no_write():
    out = run(None, config={"write": False})
    assert out["summary"]["n_cases"] == 20  # 6 缺陷 + 4 边界缺陷 + 4 正常 + 6 修复
    assert set(out["result"]["case_type"]) == {"defect", "edge", "normal", "fixed"}


def test_run_custom_no_write():
    out = run([G.NORMALS[0]], config={"write": False})
    assert out["summary"]["n_cases"] == 1
    assert out["result"].iloc[0]["verdict"] == "pass"


def test_run_duplicate_raises():
    a, b = dict(G.NORMALS[0]), dict(G.NORMALS[1])
    a["name"] = b["name"] = "同名策略"
    try:
        run([a, b], config={"write": False})
        raise AssertionError("重名应报错")
    except AssertionError as exc:
        assert "主键重复" in str(exc)


def test_render_html_smoke():
    out = run(None, config={"write": False})
    p = Path(__file__).resolve().parent / "_test_dash.html"
    render_html(out["result"], out["summary"], p)
    txt = p.read_text(encoding="utf-8")
    assert "策略放行协议" in txt and "放行" in txt and "拒绝" in txt
    p.unlink(missing_ok=True)


def test_production_parquet_if_present():
    root = Path(__file__).resolve().parents[2]
    pq = root / "生产产物" / "数据库.parquet"
    if not pq.exists():
        print("SKIP test_production_parquet_if_present (no parquet)")
        return
    df = pd.read_parquet(pq)
    assert len(df) >= 1
    assert set(OUTPUT_COLUMNS).issubset(df.columns)
    assert df["build_id"].eq(BUILD_ID).all()
    assert df["data_version"].eq(DATA_VERSION).all()
    assert set(df["verdict"]).issubset({"pass", "reject", "insufficient"})


def main():
    tests = [
        test_recall_100,
        test_false_positive_0,
        test_no_missed_defects,
        test_edge_defect_hits_correct_rule,
        test_repair_closed_loop,
        test_defect_hits_correct_rule,
        test_gate_reject_if_any_defect,
        test_gate_insufficient_when_missing_field,
        test_gate_pass_when_all_healthy,
        test_check_lookahead_direct,
        test_check_significance_direct,
        test_check_cost_direct,
        test_check_overfit_direct,
        test_check_survivorship_direct,
        test_check_leakage_direct,
        test_antitest_significance_evidence_consistent,
        test_antitest_lookahead_signal_after_trade,
        test_antitest_overfit_positive_oos_gap,
        test_real_case_reject,
        test_validate_input_none,
        test_validate_input_wrong_type,
        test_validate_input_empty_list,
        test_validate_strategy_missing_field,
        test_validate_strategy_wrong_type,
        test_validate_strategy_p_range,
        test_run_default_no_write,
        test_run_custom_no_write,
        test_run_duplicate_raises,
        test_render_html_smoke,
        test_production_parquet_if_present,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
