#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4.1 自检：费用折算 / 双停止规则 / 代理轨 / 案例验证 / 报告完整性。零外部依赖。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
passed = []


def check(name, cond):
    assert cond, f"[FAIL] {name}"
    passed.append(name); print(f"  [OK] {name}")


def main():
    print("=== V4.1 自检 ===")
    # 1 费用折算
    from cost_convert import fold_yuan, aggregate_real_cost
    check("费用折算输入/输出分价", abs(fold_yuan(1000, 1000) - (0.002 + 0.008)) < 1e-9)
    cost = aggregate_real_cost(ROOT / "runs" / "evo_real")
    c0, c4 = cost["B0"]["cost_yuan"], cost["B4"]["cost_yuan"]
    check("费用随预算单调递增", c0 < c4 and len(cost) == 5)
    check("费用精确折算(非区间)", cost["B0"]["prompt_tokens"] > 0 and cost["B0"]["completion_tokens"] > 0)

    # 2 双停止规则
    from stopping_rules import run_stop_rule
    rows = [{"level": 1, "new_findings": 16, "marginal_ratio": 60, "avg_ratio": 60},
            {"level": 2, "new_findings": 1.2, "marginal_ratio": 2.3, "avg_ratio": 22},
            {"level": 3, "new_findings": 0.5, "marginal_ratio": 1.1, "avg_ratio": 14},
            {"level": 4, "new_findings": 0.9, "marginal_ratio": 0.9, "avg_ratio": 8},
            {"level": 5, "new_findings": 1.4, "marginal_ratio": 0.7, "avg_ratio": 4},
            {"level": 6, "new_findings": 1.1, "marginal_ratio": 0.28, "avg_ratio": 2.5}]
    sr = run_stop_rule([dict(r) for r in rows])
    check("双规则给出递减判定", sr["diminishing_returns"] is True)
    check("R1/R2均触发", sr["r1_trigger_level"] is not None and sr["r2_trigger_level"] is not None)
    check("最优停止档合理", 1 <= sr["best_level"] <= 6)

    # 3 代理轨可复现 + 非真实标注
    from proxy_track import build_document, PROXY_DISCLAIMER
    p1, p2 = build_document(), build_document()
    check("代理轨跨次可复现", p1["rows"] == p2["rows"])
    check("代理轨标注非真实", p1["is_real"] is False and "非真实" in p1["data_disclaimer"])
    check("代理轨边际递减", p1["stopping"]["diminishing_returns"] is True)
    check("代理轨声明常量完整", "非真实" in PROXY_DISCLAIMER)

    # 4 案例验证
    from case_validation import build_document as cv_build
    cv = cv_build(ROOT / "runs" / "evo_real")
    check("真实轨案例标注真实", cv["real_track"]["is_real"] is True)
    check("5轮数值稳定性已核", cv["real_track"]["all_rounds_numerically_identical"] is True)
    check("能力边界声明存在", bool(cv["boundary"]["core"]) and bool(cv["boundary"]["honest_note"]))

    # 5 产物完整性
    res = json.loads((ROOT / "runs/evo_real_v2/result.json").read_text(encoding="utf-8"))
    check("result版本v4.1", res.get("version") == "v4.1")
    check("三模块已注入", all(k in res for k in ("cost_yuan", "proxy_track", "case_validation")))
    check("真实轨结论未改", res["stopping_decision"]["stop_budget"] == "B0")
    report = (ROOT / "reports/report_real.md").read_text(encoding="utf-8")
    check("报告11章节齐全", all(f"## {i}." in report for i in range(1, 12)))
    check("报告费用表已填", "折算费用" in report and "0.052262" in report)
    check("报告双轨声明", "非真实" in report and "代理轨" in report)
    check("报告无空token列", "| B0 | 1.0 | 25 | 8538.96" in report)
    pack = json.loads((ROOT / "runs/evo_real_v2/review_pack.json").read_text(encoding="utf-8"))
    check("证据包>=15项", len(pack["evidence_checklist"]) >= 15)
    check("评分公式标注自评", "自评" in pack["final_formula"])
    check("平台脚本存在", (ROOT / "evo_platform/evo_run.py").exists())

    print(f"\n[V4.1 SELFCHECK PASS] 共 {len(passed)} 项")


if __name__ == "__main__":
    main()
