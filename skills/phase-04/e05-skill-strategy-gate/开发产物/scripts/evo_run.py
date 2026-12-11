# -*- coding: utf-8 -*-
"""
EVO 平台真实入口执行记录器（skill-strategy-gate / 策略放行协议）

用途：在 EVO forge 研究工作台真实执行「策略放行协议」三态门禁，
     对 20 条冻结案例逐条跑检测器，打印完整的「输入 → 输出」记录并落盘留痕，
     满足官方任务 TS202610198B20CD「必须从平台真实入口执行并留下输入与输出记录」。

依赖：同目录 gate.py（6 检测器 + 三态门禁）+ datasource.py（冻结案例加载）。
     纯标准库，无第三方依赖，适配 EVO Python 3.11 环境。

产出：
  1. 控制台 stdout —— 每条案例的 输入(12字段) → verdict → 逐检测器 evidence
  2. reports/evo_platform_record.json —— 完整结构化执行记录（platform/run_id/summary/records）
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import datasource as DS  # noqa: E402
import gate as G  # noqa: E402

PLATFORM = "EVO forge (PandaAI 研究工作台)"
TEAM = "paaae8f68688b"
SKILL = "strategy-gate"
DATA_VERSION = "strategy-gate-v2"

CASE_LABEL = {"defect": "标准缺陷", "edge": "边界缺陷(漏报验证)", "normal": "正常", "fixed": "修复"}


def build_record(platform: str, run_id: str, update_time: str) -> dict:
    cases = DS.load_cases()  # 20 条冻结案例
    records = []
    for case_type, s in cases:
        s = dict(s)
        verdict, findings = G.gate(s)
        records.append({
            "case_type": case_type,
            "input": s,
            "output": {"verdict": verdict, "findings": findings},
        })

    def cnt(t: str, v: str) -> int:
        return sum(1 for r, c in zip(records, cases) if c[0] == t and r["output"]["verdict"] == v)

    n_defect = sum(1 for c in cases if c[0] == "defect")
    n_edge = sum(1 for c in cases if c[0] == "edge")
    n_normal = sum(1 for c in cases if c[0] == "normal")
    n_fixed = sum(1 for c in cases if c[0] == "fixed")

    summary = {
        "n_cases": len(records),
        "检出率(召回)": f"{cnt('defect', 'reject') + cnt('edge', 'reject')}/{n_defect + n_edge}",
        "漏报(假阴性)": f"{n_edge - cnt('edge', 'reject')}/{n_edge}",
        "误伤率(误报)": f"{n_normal - cnt('normal', 'pass')}/{n_normal}",
        "修复复检闭环": f"{cnt('fixed', 'pass')}/{n_fixed}",
    }
    return {
        "platform": platform,
        "team": TEAM,
        "skill": SKILL,
        "data_version": DATA_VERSION,
        "run_id": run_id,
        "update_time": update_time,
        "summary": summary,
        "records": records,
    }


def main() -> None:
    run_id = "evo-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    update_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print("=" * 74)
    print("[EVO平台执行] 策略放行协议 · 三态门禁 真实入口执行")
    print(f"[EVO平台执行] platform = {PLATFORM}")
    print(f"[EVO平台执行] team     = {TEAM}")
    print(f"[EVO平台执行] run_id   = {run_id}")
    print(f"[EVO平台执行] 时间     = {update_time}")
    print(f"[EVO平台执行] 检测器   = 6 类硬伤（前视/统计不显著/忽略成本/过拟合/幸存者偏差/数据泄漏）")
    print("=" * 74)

    doc = build_record(PLATFORM, run_id, update_time)
    cases = DS.load_cases()

    for rec, (case_type, _s) in zip(doc["records"], cases):
        s = rec["input"]
        verdict = rec["output"]["verdict"]
        findings = rec["output"]["findings"]
        print("")
        print(f"### [{CASE_LABEL[case_type]}] {s.get('name')}")
        print(f"    INPUT : {json.dumps(s, ensure_ascii=False)}")
        print(f"    OUTPUT: verdict = {verdict}")
        for f in findings:
            mark = {"reject": "✗", "pass": "✓", "insufficient": "?"}[f["status"]]
            print(f"      {mark} [{f['status']}] {f['check']}: {f['evidence']}")

    print("")
    print("=" * 74)
    print("[EVO平台执行] 冻结基线对照结果（20 条案例）")
    for k, v in doc["summary"].items():
        print(f"    {k} = {v}")
    print("=" * 74)

    # 落盘留痕（ASCII 路径，避免环境编码问题）
    out = Path(__file__).resolve().parent.parent / "reports" / "evo_platform_record.json"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[EVO平台执行] 已写入结构化执行记录: {out}")
    except Exception as e:  # noqa: BLE001
        print(f"[EVO平台执行] 落盘失败（不影响控制台留痕）: {e}")

    print(f"[EVO平台执行] DONE  run_id={run_id}")


if __name__ == "__main__":
    main()
