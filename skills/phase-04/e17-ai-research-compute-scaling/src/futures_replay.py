#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2 期货模拟赛核验 / 等价回放边界声明。

题目要求：交易执行部分用期货模拟赛核验；品种或接口不支持时事先明确等价回放范围。

现实约束（诚实声明）：
- 当前环境未连接 EVO 交易执行通道，也未接入期货模拟赛下单接口；
- 因此本交付【不声称完成实盘/模拟赛下单核验】；
- 改为"等价回放"：用冻结评价集的判定结果作为研究决策信号，回放对比
  '全档加算力策略' vs '停止规则策略' 在决策层面的差异（成本/正确率），
  并把交易执行核验列为【边界外 - 待接入模拟赛后补】。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_json


def replay_from_curve(aggregate_curve: list, stop: dict) -> dict:
    """等价回放：把各档的判分正确率视作'研究决策信号质量'，对比停止策略vs满档策略。"""
    by_b = {r["budget"]: r for r in aggregate_curve}
    stop_b = stop["stop_budget"]
    full = by_b.get("B4")
    stp = by_b.get(stop_b, by_b.get("B0"))
    return {
        "replay_type": "等价回放（非期货模拟赛实盘核验）",
        "boundary_statement": (
            "当前未接入期货模拟赛下单接口，交易执行核验不在本次交付范围内。"
            "本回放仅比较研究决策信号质量（判分正确率）与成本，不等同于交易收益核验。"
        ),
        "in_scope": ["研究决策信号质量对比", "计算成本对比", "停止规则一致性"],
        "out_of_scope": ["期货实盘/模拟赛下单", "成交滑点与手续费", "资金曲线与夏普", "策略容量"],
        "full_load_strategy": {"budget": "B4", "accuracy": full["avg_accuracy"] if full else None,
                               "cost": full["total_cost"] if full else None},
        "stop_rule_strategy": {"budget": stop_b, "accuracy": stp["avg_accuracy"] if stp else None,
                               "cost": stp["total_cost"] if stp else None},
        "decision_parity": (abs((full["avg_accuracy"] - stp["avg_accuracy"])) <= 0.03) if (full and stp) else None,
        "requirement_to_close": "接入PandaAI期货模拟赛接口后，用同一冻结工作流输出的下单信号回测，补交易执行核验。",
    }


def save_boundary(path: str, aggregate_curve: list, stop: dict) -> dict:
    rp = replay_from_curve(aggregate_curve, stop)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rp, ensure_ascii=False, indent=2), encoding="utf-8")
    return rp


if __name__ == "__main__":
    curve = [
        {"budget": "B0", "total_cost": 20, "avg_accuracy": 0.70},
        {"budget": "B2", "total_cost": 90, "avg_accuracy": 0.79},
        {"budget": "B4", "total_cost": 210, "avg_accuracy": 0.80},
    ]
    stop = {"stop_budget": "B2"}
    rp = replay_from_curve(curve, stop)
    print("[DEMO] replay_type:", rp["replay_type"])
    print("  decision_parity:", rp["decision_parity"])
    print("  boundary:", rp["boundary_statement"][:60], "...")
