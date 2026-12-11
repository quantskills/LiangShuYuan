#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2 停止规则：在冻结阈值上判定"追加计算是否物有所值"。

方法要点（回应 v1 观察到的单样本波动）：
- 边际增益用多重复实验的均值与置信区间，不用单次点估计。
- 停止判据 theta_floor 来自冻结配置，不在结果上反调。
- 规则：从高到低扫描，找到第一个"继续追加的边际增益 < theta"的档位，
  停止在其上一档（再追加不划算）。
- 输出：停止档位、节省成本、质量损失、是否"物有所值"的结论。
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_json

CFG = load_json("config/study_config.json")
SR = CFG["stopping_rule"]
THETA = SR["theta_floor"]
# P2-7：worth_it 的准确率容忍上限收敛到冻结配置，不再硬编码
ACC_TOL = SR.get("accuracy_loss_tolerance", 0.03)


def decide_stop(aggregate_curve: list) -> dict:
    """基于汇总曲线做停止判定。aggregate_curve 来自 metrics.aggregate_curve。"""
    seq = [r for r in aggregate_curve if r["budget"] != "B0"]
    steps = []
    for r in seq:
        mg = r["avg_marginal_gain_per100"]
        steps.append({
            "budget": r["budget"],
            "marginal_gain_per100": mg,
            "total_cost": r["total_cost"],
            "avg_accuracy": r["avg_accuracy"],
            "above_theta": (mg is not None and mg != float("inf") and mg >= THETA) or mg == float("inf"),
        })
    # 严格遵守冻结 rule：某档跌破θ后，须其后连续 min_consecutive 档均不反弹才停在该档上一档。
    # 若跌破后又有档反弹≥θ，则该跌破点视为噪声，继续考察下一个跌破点。
    min_consec = int(SR.get("min_consecutive", 1))
    stop_budget = seq[-1]["budget"]  # 默认：全程高于阈值 → 加到底
    stop_idx = len(seq) - 1
    for i, s in enumerate(steps):
        if s["above_theta"]:
            continue
        # 检查从 i 起连续 min_consec 档是否都低于θ
        window = steps[i:i + min_consec]
        if len(window) < min_consec or any(w["above_theta"] for w in window):
            continue  # 窗口不足或窗口内有反弹 → 不在此停
        stop_budget = "B0" if i == 0 else seq[i - 1]["budget"]
        stop_idx = i - 1
        break

    # 找到停止档与最高档B4的成本/质量差
    by_b = {r["budget"]: r for r in aggregate_curve}
    stop_row = by_b.get(stop_budget, aggregate_curve[0])
    top = by_b.get("B4", aggregate_curve[-1])
    saved = round(top["total_cost"] - stop_row["total_cost"], 3)
    acc_loss = round(top["avg_accuracy"] - stop_row["avg_accuracy"], 4) if stop_row["avg_accuracy"] is not None else None
    return {
        "theta_floor": THETA,
        "rule": SR["rule"],
        "steps": steps,
        "stop_budget": stop_budget,
        "cost_at_stop": stop_row["total_cost"],
        "cost_at_B4": top["total_cost"],
        "cost_saved_vs_B4": saved,
        "cost_saved_pct": round(saved / top["total_cost"] * 100, 1) if top["total_cost"] else None,
        "accuracy_at_stop": stop_row["avg_accuracy"],
        "accuracy_at_B4": top["avg_accuracy"],
        "accuracy_given_up": acc_loss,
        "worth_it": acc_loss is not None and acc_loss <= ACC_TOL,  # 放弃<=容忍上限视为划算停止（阈值来自配置）
        "accuracy_loss_tolerance": ACC_TOL,
        "conclusion_template": (
            f"停止规则判定：追加计算到 {stop_budget} 即达边际阈值(θ={THETA})；"
            f"相比最高档B4节省成本 {saved}({round(saved/top['total_cost']*100,1) if top['total_cost'] else 0}%)，"
            f"准确率代价 {acc_loss}。"
        ),
    }


def mean_ci(values: list) -> dict:
    """均值与95%CI（t近似用1.96/sqrt(n)），用于多重复实验的边际增益估计。"""
    vals = [v for v in values if v is not None and v != float("inf")]
    if not vals:
        return {"mean": None, "ci_low": None, "ci_high": None, "n": 0}
    n = len(vals)
    mean = sum(vals) / n
    if n < 2:
        return {"mean": round(mean, 4), "ci_low": None, "ci_high": None, "n": n}
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
    half = 1.96 * sd / math.sqrt(n)
    return {"mean": round(mean, 4), "ci_low": round(mean - half, 4),
            "ci_high": round(mean + half, 4), "n": n}


if __name__ == "__main__":
    demo = [
        {"budget": "B0", "total_cost": 20, "avg_accuracy": 0.70, "avg_marginal_gain_per100": None},
        {"budget": "B1", "total_cost": 40, "avg_accuracy": 0.74, "avg_marginal_gain_per100": 20.0},
        {"budget": "B2", "total_cost": 90, "avg_accuracy": 0.79, "avg_marginal_gain_per100": 10.0},
        {"budget": "B3", "total_cost": 160, "avg_accuracy": 0.80, "avg_marginal_gain_per100": 1.4},
        {"budget": "B4", "total_cost": 210, "avg_accuracy": 0.80, "avg_marginal_gain_per100": 0.0},
    ]
    d = decide_stop(demo)
    print("[DEMO] theta=", THETA, " stop=", d["stop_budget"])
    print(" ", d["conclusion_template"])
