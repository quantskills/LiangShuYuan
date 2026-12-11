#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1 边际收益指标：把判分结果 + 成本代理 → 边际收益曲线。

边际有效结论增益 = (本档有效结论 - 上档有效结论) / (本档成本 - 上档成本) × 100
即"每多花100单位成本，多换来几个有效结论"。这是停止规则的判据。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scorer import score_run, _load_answers


def filter_by_split(task_id: str, outputs: dict, split: str) -> dict:
    """按冻结评价集的 split 标签过滤模型输出，用于 dev/holdout 分离验证。
    outputs: {item_id: raw_output} → 只保留 split 命中的题。"""
    bank = _load_answers(task_id)
    return {iid: raw for iid, raw in outputs.items()
            if bank.get(iid, {}).get("split") == split}


def build_curve(task_id: str, runs: dict) -> list:
    """runs: {budget_id: {cost:..., outputs:{item_id:raw}}} → 按B0..B4排序的曲线"""
    order = ["B0", "B1", "B2", "B3", "B4"]
    curve = []
    for bid in order:
        if bid not in runs:
            continue
        r = runs[bid]
        sc = score_run(task_id, r["outputs"])
        cost = r["cost"]
        curve.append({
            "budget": bid,
            "accuracy": sc["accuracy"],
            "valid_conclusions": sc["valid_conclusions"],
            "errors": sc["errors"],
            "cost": cost["primary_cost"],
            "cost_source": cost["primary_cost_source"],
            "call_count": cost["call_count"],
            "wall_time_sec": cost["wall_time_sec"],
            "token_mode": cost["token_mode"],
            "total_tokens": cost.get("total_tokens"),
            "reasoning_tokens": cost.get("reasoning_tokens"),
        })
    # 计算边际量（相对上一档）
    for i, row in enumerate(curve):
        if i == 0:
            row["delta_valid"] = None
            row["delta_cost"] = None
            row["marginal_gain_per100"] = None
            continue
        prev = curve[i - 1]
        dv = row["valid_conclusions"] - prev["valid_conclusions"]
        dc = row["cost"] - prev["cost"]
        row["delta_valid"] = dv
        row["delta_cost"] = round(dc, 3) if dc is not None else None
        row["marginal_gain_per100"] = round(dv / dc * 100, 4) if dc and dc > 0 else (None if dv == 0 else float("inf"))
    return curve


def aggregate_curve(curves: dict) -> list:
    """三任务等权平均：{task_id: curve} → 汇总曲线"""
    order = ["B0", "B1", "B2", "B3", "B4"]
    out = []
    for i, bid in enumerate(order):
        accs = [curves[t][i]["accuracy"] for t in curves if len(curves[t]) > i]
        vals = [curves[t][i]["valid_conclusions"] for t in curves if len(curves[t]) > i]
        errs = [curves[t][i]["errors"] for t in curves if len(curves[t]) > i]
        costs = [curves[t][i]["cost"] for t in curves if len(curves[t]) > i]
        gains = [curves[t][i]["marginal_gain_per100"] for t in curves
                 if len(curves[t]) > i and curves[t][i]["marginal_gain_per100"] is not None]
        finite = [g for g in gains if g != float("inf")]
        toks = [curves[t][i]["total_tokens"] for t in curves
                if len(curves[t]) > i and curves[t][i].get("total_tokens") is not None]
        reasons = [curves[t][i]["reasoning_tokens"] for t in curves
                   if len(curves[t]) > i and curves[t][i].get("reasoning_tokens") is not None]
        out.append({
            "budget": bid,
            "avg_accuracy": round(sum(accs) / len(accs), 4) if accs else None,
            "total_valid": sum(vals),
            "total_errors": sum(errs),
            "total_cost": round(sum(costs), 3),
            "total_tokens": round(sum(toks), 2) if toks else None,
            "reasoning_tokens": round(sum(reasons), 2) if reasons else None,
            "avg_marginal_gain_per100": round(sum(finite) / len(finite), 4) if finite else None,
        })
    return out
