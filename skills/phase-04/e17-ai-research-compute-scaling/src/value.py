#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2 价值验收：把"停止规则带来的决策改变"映射为 V 档位(0/0.6/0.8/1.0)。

V 的四档锚点（题目给定）：
  0.00 —— 无有效证据/无法复跑
  0.60 —— 有效交付，证明边际收益递减存在，给出停止阈值，但未落到决策
  0.80 —— 停止规则改变了研究决策，量化了成本节省与质量代价
  1.00 —— 停止规则同时在holdout验证，并映射到交易/研究决策改善且边界清晰
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_json

VA = load_json("config/study_config.json")["value_acceptance"]
CAND = VA["V_candidates"]


def assess(stop: dict, holdout_ok: bool, decision_impact: dict, replay_boundary_declared: bool) -> dict:
    """根据证据强度给 V 建议分（最终由负责人确认）。"""
    evidence = []
    if stop.get("stop_budget"):
        evidence.append("已给出停止档位")
    if stop.get("cost_saved_pct") is not None:
        evidence.append("已量化成本节省")
    if stop.get("accuracy_given_up") is not None:
        evidence.append("已量化质量代价")
    if holdout_ok:
        evidence.append("holdout验证通过")
    if decision_impact.get("changed_decision"):
        evidence.append("改变了实际决策")
    if replay_boundary_declared:
        evidence.append("期货回放边界已声明")

    score = 0.0
    if stop.get("stop_budget") and stop.get("cost_saved_pct") is not None:
        score = 0.60
    if score == 0.60 and decision_impact.get("changed_decision"):
        score = 0.80
    if score == 0.80 and holdout_ok and replay_boundary_declared:
        score = 1.00
    if score not in CAND:
        score = 0.0

    return {
        "V_suggested": score,
        "V_candidates": CAND,
        "evidence": evidence,
        "decision_impact": decision_impact,
        "holdout_validated": holdout_ok,
        "replay_boundary_declared": replay_boundary_declared,
        "note": "V为建议分，须由负责人确认后生效；评审模型DeepSeek Flash整理证据。",
        "acceptance_text": (
            f"相对冻结基线B0，停止规则把研究工作流从'一味加算力'改为'到{stop.get('stop_budget')}档即停'，"
            f"节省成本约{stop.get('cost_saved_pct')}%，准确率代价{stop.get('accuracy_given_up')}。"
            f"适用边界：仅限冻结模型/任务/工作流，跨模型或开放策略搜索不适用。"
        ),
    }


if __name__ == "__main__":
    stop = {"stop_budget": "B2", "cost_saved_pct": 35.0, "accuracy_given_up": 0.01}
    impact = {"changed_decision": True, "what": "追加计算从全程加到B4改为到停止档即止"}
    a = assess(stop, holdout_ok=True, decision_impact=impact, replay_boundary_declared=True)
    print("[DEMO] V_suggested =", a["V_suggested"])
    print(" ", a["acceptance_text"])
