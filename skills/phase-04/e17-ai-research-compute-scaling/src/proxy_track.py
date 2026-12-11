#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""代理轨（机制演示，非真实数据）：best-of-n 多数投票的边际收益递减 + 双停止规则验证。

⚠️ 数据性质声明（不可删除）：
  本轨用确定性弱推理器（每题单次正确率 p_i，seed=20261118 冻结）模拟采样，
  全部 token/费用/正确率为【明确标注的代理值】，不是真实 LLM 调用结果，不冒充真实数据。
  用途：演示「追加计算预算 → 边际收益递减 → R1/R2 停止」的方法学机制，
  与真实轨（DeepSeek-V4-Pro 真实调用）结论方向对照。算法口径对齐官方参考包 budget.py。

为什么需要本轨：真实轨的被测模型是强模型 + 结构化判题，B0 即满分，边际恒 0（可靠负结果），
  无法展示教科书式的递减曲线。代理轨补上「方法完整性」这一维度，证明分析框架本身
  能正确识别递减与停止档；两轨结论方向一致（都指向「早停」）。
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from stopping_rules import run_stop_rule

SEED = 20261118
N_PROBLEMS = 25              # 对齐真实轨评价集规模（T1=9 + T2=6 + T3=10）
N_EASY, N_MEDIUM = 8, 9      # 简单8 / 中等9 / 困难8
EASY_P = (0.70, 0.76)
MEDIUM_P = (0.60, 0.66)
HARD_P = (0.53, 0.58)
LEVELS = (1, 3, 5, 9, 17, 33)
REPS = 50
TOKENS_PER_SAMPLE = 512
SECONDS_PER_SAMPLE = 1.2
PRICE_PER_1K = 0.02          # 代理综合单价（对齐官方 budget.py）

PROXY_DISCLAIMER = (
    "【代理轨·机制演示·非真实】本轨 token/费用/正确率由确定性弱推理器模拟生成"
    "（seed=20261118），不是真实 LLM 调用；仅用于演示边际递减与停止规则方法，"
    "不冒充真实结果、不参与真实结论判定。"
)


def freeze_problems(seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for pid in range(N_PROBLEMS):
        if pid < N_EASY:
            tier, lo, hi = "easy", *EASY_P
        elif pid < N_EASY + N_MEDIUM:
            tier, lo, hi = "medium", *MEDIUM_P
        else:
            tier, lo, hi = "hard", *HARD_P
        p = lo + (hi - lo) * rng.random()
        out.append({"pid": pid, "tier": tier, "p_true": round(p, 4)})
    return out


def _sample_correct(p: dict, n: int, seed: int) -> int:
    rng = random.Random((seed * 1000003 + p["pid"] * 9176) & 0xFFFFFFFF)
    return sum(1 for _ in range(n) if rng.random() < p["p_true"])


def _vote(correct: int, n: int) -> str:
    wrong = n - correct
    return "correct" if correct > wrong else ("wrong" if correct < wrong else "undecided")


def scan(seed: int = SEED, levels: tuple = LEVELS, reps: int = REPS) -> list[dict]:
    problems = freeze_problems(seed)
    rows = []
    prev_correct = prev_wrong = prev_cost = 0.0
    for n in levels:
        tc = tw = tu = 0
        for rep in range(reps):
            for p in problems:
                v = _vote(_sample_correct(p, n, seed + rep), n)
                if v == "correct":
                    tc += 1
                elif v == "wrong":
                    tw += 1
                else:
                    tu += 1
        correct = round(tc / reps, 2)
        wrong = round(tw / reps, 2)
        undecided = round(tu / reps, 2)
        tokens = n * TOKENS_PER_SAMPLE * N_PROBLEMS
        seconds = round(n * SECONDS_PER_SAMPLE * N_PROBLEMS, 1)
        cost = round(tokens / 1000 * PRICE_PER_1K, 4)
        new_findings = round(correct - prev_correct, 2)
        error_reduction = round(prev_wrong - wrong, 2)
        marginal_cost = round(cost - prev_cost, 4)
        marginal_ratio = round(new_findings / marginal_cost, 4) if marginal_cost > 0 else float("inf")
        avg_ratio = round(correct / cost, 4) if cost > 0 else float("inf")
        rows.append({
            "level": levels.index(n) + 1,
            "samples": n, "tokens": tokens, "seconds": seconds, "cost_yuan": cost,
            "n_correct": correct, "n_wrong": wrong, "n_undecided": undecided,
            "new_findings": new_findings, "error_reduction": error_reduction,
            "marginal_cost": marginal_cost, "marginal_ratio": marginal_ratio,
            "avg_ratio": avg_ratio, "stop": False, "stop_rule": "",
        })
        prev_correct, prev_wrong, prev_cost = correct, wrong, cost
    return rows


def build_document() -> dict:
    rows = scan()
    sr = run_stop_rule(rows)
    return {
        "track": "proxy",
        "data_disclaimer": PROXY_DISCLAIMER,
        "is_real": False,
        "method": "确定性弱推理器 + best-of-n 多数投票（self-consistency）",
        "freeze": {"seed": SEED, "n_problems": N_PROBLEMS, "levels": list(LEVELS), "reps": REPS,
                   "tiers": {"easy": N_EASY, "medium": N_MEDIUM, "hard": N_PROBLEMS - N_EASY - N_MEDIUM}},
        "cost_model": {"tokens_per_sample": TOKENS_PER_SAMPLE, "seconds_per_sample": SECONDS_PER_SAMPLE,
                       "price_per_1k_tokens": PRICE_PER_1K, "is_proxy": True},
        "rows": rows,
        "stopping": sr,
    }


def main():
    import json
    doc = build_document()
    out = Path("runs/evo_real_v2/proxy_track.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(PROXY_DISCLAIMER)
    print(f"\n[PROXY TRACK] -> {out}")
    print(f"{'档':>2} {'n':>3} {'token':>8} {'费用¥':>9} {'正确':>6} {'新增有效':>8} {'收益/成本':>9}")
    for r in doc["rows"]:
        print(f"{r['level']:>2} {r['samples']:>3} {r['tokens']:>8} {r['cost_yuan']:>9.4f} "
              f"{r['n_correct']:>6} {r['new_findings']:>8} {r['marginal_ratio']:>9.2f}")
    print("\n" + doc["stopping"]["conclusion"])


if __name__ == "__main__":
    main()
