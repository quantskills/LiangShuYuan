#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2 自检：停止规则/价值验收/回放边界/稳健化判定。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
passed = []


def check(name, cond):
    assert cond, f"[FAIL] {name}"
    passed.append(name); print(f"  [OK] {name}")


def main():
    print("=== V2 自检 ===")
    from stopping import decide_stop, mean_ci, THETA
    curve = [
        {"budget": "B0", "total_cost": 20, "avg_accuracy": 0.70, "avg_marginal_gain_per100": None},
        {"budget": "B1", "total_cost": 40, "avg_accuracy": 0.74, "avg_marginal_gain_per100": 20.0},
        {"budget": "B2", "total_cost": 90, "avg_accuracy": 0.79, "avg_marginal_gain_per100": 10.0},
        {"budget": "B3", "total_cost": 160, "avg_accuracy": 0.80, "avg_marginal_gain_per100": 0.01},
        {"budget": "B4", "total_cost": 210, "avg_accuracy": 0.80, "avg_marginal_gain_per100": 0.0},
    ]
    stop = decide_stop(curve)
    check("停止档位=B2(B3边际<theta)", stop["stop_budget"] == "B2")
    check("成本节省>0", stop["cost_saved_pct"] > 0)
    check("theta来自冻结配置", THETA == 0.02)

    # P2-7：worth_it 容忍上限来自配置
    from stopping import ACC_TOL
    check("worth_it容忍上限来自配置", ACC_TOL == 0.03)
    # 停止规则反弹校验：实现须与冻结rule一致（跌破后连续档不反弹才停）
    import stopping as _s
    bump_curve = [
        {"budget": "B0", "total_cost": 20, "avg_accuracy": 0.70, "avg_marginal_gain_per100": None},
        {"budget": "B1", "total_cost": 40, "avg_accuracy": 0.74, "avg_marginal_gain_per100": 20.0},
        {"budget": "B2", "total_cost": 90, "avg_accuracy": 0.79, "avg_marginal_gain_per100": 10.0},
        {"budget": "B3", "total_cost": 160, "avg_accuracy": 0.80, "avg_marginal_gain_per100": -0.5},
        {"budget": "B4", "total_cost": 210, "avg_accuracy": 0.86, "avg_marginal_gain_per100": 9.0},
    ]
    _orig = _s.SR["min_consecutive"]
    _s.SR["min_consecutive"] = 2
    check("跌破后反弹则跳过该停止点", _s.decide_stop(bump_curve)["stop_budget"] == "B4")
    _s.SR["min_consecutive"] = _orig

    ci = mean_ci([8.0, 9.0, 10.0, 11.0])
    check("CI均值正确", ci["mean"] == 9.5 and ci["n"] == 4)

    from value import assess
    impact = {"changed_decision": True}
    v = assess(stop, holdout_ok=True, decision_impact=impact, replay_boundary_declared=True)
    check("V建议=1.0(全证据)", v["V_suggested"] == 1.0)

    from futures_replay import replay_from_curve
    rp = replay_from_curve(curve, stop)
    check("回放类型标注为等价回放", "等价回放" in rp["replay_type"])
    check("交易执行列为边界外", "期货实盘/模拟赛下单" in rp["out_of_scope"])
    check("边界声明非空", len(rp["boundary_statement"]) > 20)

    # v2 pilot结果文件存在且字段完整
    import json
    r = json.loads((ROOT / "runs" / "pilot_v2" / "result.json").read_text(encoding="utf-8"))
    for k in ["marginal_gain_ci", "stopping_decision", "value_acceptance", "futures_replay"]:
        check(f"v2结果含{k}", k in r)
    check("token免责声明存在", "不宣称" in r["source_disclaimer"])

    print(f"\n[V2 SELFCHECK PASS] 共 {len(passed)} 项")


if __name__ == "__main__":
    main()
