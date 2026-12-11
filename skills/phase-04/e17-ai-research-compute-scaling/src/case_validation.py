#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""案例验证与能力边界（双轨）。

真实轨：逐轮核对 5 轮精修的数值答案是否变化 —— 实测完全一致（0 次改变），
  这是「强模型 + 结构化判题追加计算无收益」的直接证据，诚实呈现为可靠负结果。
代理轨：困难档（p≈0.55）才出现边际递减，标定 best-of-n 的能力边界。

绝不虚构「追加计算改对错题」的案例；若真实数据里没有，就如实写没有。
"""
from __future__ import annotations

import json
import re
from pathlib import Path


def extract_numeric(text: str) -> list[str]:
    return re.findall(r":\s*(-?\d+\.?\d*)", text)


def real_track_round_stability(runs_dir: Path) -> dict:
    """核对真实轨 B4 各档 5 轮精修的数值答案是否跨轮变化。"""
    checks = []
    for jf in sorted(runs_dir.glob("*_B4_trace.json")):
        d = json.loads(jf.read_text(encoding="utf-8"))
        rounds = [rd.get("output_content", "") for rd in d.get("rounds_detail", [])]
        nums = [extract_numeric(o) for o in rounds]
        stable = len(set(tuple(x) for x in nums)) == 1
        checks.append({
            "file": jf.name,
            "rounds": len(rounds),
            "numeric_answer_stable_across_rounds": stable,
            "distinct_numeric_versions": len(set(tuple(x) for x in nums)),
        })
    all_stable = bool(checks) and all(c["numeric_answer_stable_across_rounds"] for c in checks)
    return {
        "method": "逐轮抽取数值答案，比较 B4 档 5 轮精修是否改变数值结论",
        "task_checks": checks,
        "all_rounds_numerically_identical": all_stable,
        "finding": (
            "真实轨 5 轮精修的数值答案逐轮完全一致，追加计算 0 次改变结论。"
            "这是「强模型(DeepSeek-V4-Pro)+判据明确的结构化任务，B0 即满分、追加计算无收益」的直接证据，"
            "属可靠负结果，不外推到弱模型或开放式任务。"
            if all_stable else
            "部分任务跨轮数值答案发生变化，需逐题核查变化方向（是否改对/改错）。"
        ),
        "is_real": True,
    }


def boundary_statement() -> dict:
    return {
        "core": "追加计算（best-of-n / 多轮精修）只能消除采样噪声，救不了模型对某类信号的系统性误判；"
                "当任务判据明确且模型足够强时，B0 即达上限，追加计算的边际收益为 0。",
        "real_track_boundary": "本次真实轨模型强、任务结构化，B0 全对 → 追加计算无用武之地（可靠负结果）。",
        "proxy_track_boundary": "代理轨困难档 p≈0.55 才呈现边际递减，说明『任务越难/模型越弱，最优预算越靠后』。",
        "honest_note": "不虚构『追加计算改对真实错题』的案例；本评价集内强模型无误判可改，故如实记录 0 次改变。",
    }


def build_document(runs_dir: Path) -> dict:
    return {
        "real_track": real_track_round_stability(runs_dir),
        "boundary": boundary_statement(),
    }


def main():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    doc = build_document(Path("runs/evo_real"))
    out = Path("runs/evo_real_v2/case_validation.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[CASE VALIDATION] -> {out}")
    print("真实轨各档5轮数值稳定性:")
    for c in doc["real_track"]["task_checks"]:
        print(f"  {c['file']}: rounds={c['rounds']} 稳定={c['numeric_answer_stable_across_rounds']} "
              f"版本数={c['distinct_numeric_versions']}")
    print("结论:", doc["real_track"]["finding"])


if __name__ == "__main__":
    main()
