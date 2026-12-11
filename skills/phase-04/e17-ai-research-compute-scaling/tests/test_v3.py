#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3 自检：EVO交付包完整性 / 报告生成 / 证据包 / 提示词卡。"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
passed = []


def check(name, cond):
    assert cond, f"[FAIL] {name}"
    passed.append(name); print(f"  [OK] {name}")


def main():
    print("=== V3 自检 ===")
    # 1 EVO kit 完整
    pdir = ROOT / "evo_workspace" / "prompts"
    cards = list(pdir.glob("*.md"))
    check("15张提示词卡齐全", len(cards) == 15)
    check("manifest存在", (pdir / "manifest.json").exists())
    check("INPUT_SOP存在", (ROOT / "evo_workspace" / "INPUT_SOP.md").exists())
    b0 = (pdir / "T1_B0.md").read_text(encoding="utf-8")
    check("笔误已修(freezing不存在)", "freezing" not in b0)
    check("提示词卡含冻结标注", "冻结" in b0)
    for tf in ["input_index.csv", "output_index.csv", "call_log.csv"]:
        check(f"模板{tf}", (ROOT / "templates" / tf).exists())

    # 2 文档
    for f in ["README.md", "CHANGELOG.md", "skils/SKILL.md", "evo_workspace/run.py", "scripts/review_pack.py"]:
        check(f"交付物{f}", (ROOT / f).exists())

    # 3 报告生成（用pilot_v2结果做pipeline自检，明确是自检非结论）
    r = subprocess.run([sys.executable, str(ROOT / "src" / "report.py"),
                        "--result", "runs/pilot_v2/result.json", "--out", "reports/report_selftest.md"],
                       capture_output=True, text=True)
    check("报告生成成功", r.returncode == 0)
    check("报告SVG生成", (ROOT / "reports" / "marginal_curve.svg").exists())
    report = (ROOT / "reports" / "report_selftest.md").read_text(encoding="utf-8")
    check("报告含pilot警示", "PILOT" in report)
    check("报告含7个章节", all(f"## {i}." in report for i in range(1, 8)))

    # 4 证据包
    r2 = subprocess.run([sys.executable, str(ROOT / "scripts" / "review_pack.py"),
                         "--result", "runs/pilot_v2/result.json"], capture_output=True, text=True)
    check("证据包生成成功", r2.returncode == 0)
    pack = json.loads((ROOT / "runs" / "pilot_v2" / "review_pack.json").read_text(encoding="utf-8"))
    check("证据包清单>=10项", len(pack["evidence_checklist"]) >= 10)
    check("评审模型DeepSeek Flash", pack["review_model"] == "DeepSeek Flash")
    check("积分公式为自评口径", "自评" in pack["final_formula"] and "Q" in pack["final_formula"])

    print(f"\n[V3 SELFCHECK PASS] 共 {len(passed)} 项")


if __name__ == "__main__":
    main()
