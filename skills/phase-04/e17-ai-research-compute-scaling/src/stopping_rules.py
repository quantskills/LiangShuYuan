#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双停止规则 R1/R2（对齐官方参考包 budget.py::run_stop_rule 的口径）。

R1 边际归零：新增有效结论 < 1，连续 STREAK 档 → 停（再算也挖不出新结论）。
R2 边际不划算：边际收益/边际成本 < 划算线（每 1 元买不到 1 个有效结论）→ 停。

与既有 stopping.py（单阈值 theta=0.02）的关系：
- 既有 theta 规则用于「真实轨」（边际恒 0 → 停 B0），保留不动；
- 本模块用于「代理轨」展示教科书式边际递减 + 双规则验证，二者互补、不冲突。

纯标准库，零依赖，可复现。
"""
from __future__ import annotations

STOP_DELTA_N = 1            # R1：新增有效结论 < 1 个
STOP_STREAK = 2             # R1：连续 2 档满足
STOP_VALUE_PER_FINDING = 1.0  # R2：1 个有效结论估值（元）
STOP_RATIO = 1.0 / STOP_VALUE_PER_FINDING  # R2 划算线：1 个结论/元


def run_stop_rule(rows: list[dict]) -> dict:
    """判定 R1/R2，回填每档 stop/stop_rule，并给出最优停止档与递减验证。

    rows 需含字段：level, new_findings, marginal_cost, marginal_ratio, avg_ratio。
    """
    r2_level = None
    for r in rows:
        if r.get("new_findings", 0) > 0 and r.get("marginal_ratio", float("inf")) < STOP_RATIO:
            r2_level = r["level"]
            break

    r1_level = None
    streak = 0
    for r in rows:
        if r.get("new_findings", 0) < STOP_DELTA_N:
            streak += 1
        else:
            streak = 0
        if streak >= STOP_STREAK and r1_level is None:
            r1_level = r["level"] - STOP_STREAK + 1
            break

    earliest = min([x for x in (r1_level, r2_level) if x is not None], default=None)
    for r in rows:
        lv = r["level"]
        if earliest is not None and lv >= earliest:
            if lv == earliest:
                tags = []
                if r1_level == lv:
                    tags.append("R1边际归零")
                if r2_level == lv:
                    tags.append("R2边际不划算")
                r["stop"] = True
                r["stop_rule"] = "+".join(tags) or "停止"
            else:
                r["stop"] = True
                r["stop_rule"] = "已过停止档"
        else:
            r["stop"] = False
            r["stop_rule"] = ""

    best_level = 1
    for r in rows:
        if r.get("new_findings", 0) > 0 and r.get("marginal_ratio", 0) >= STOP_RATIO:
            best_level = r["level"]

    ar = [r.get("avg_ratio") for r in rows if r.get("avg_ratio") is not None]
    diminishing = len(ar) >= 2 and all(ar[i] > ar[i + 1] - 1e-9 for i in range(len(ar) - 1))

    return {
        "r1_trigger_level": r1_level,
        "r2_trigger_level": r2_level,
        "earliest_stop_level": earliest,
        "best_level": best_level,
        "diminishing_returns": bool(diminishing),
        "conclusion": (
            f"边际收益递减={'是' if diminishing else '否'}；"
            f"R1(边际归零)触发档={r1_level}，R2(边际不划算)触发档={r2_level}，"
            f"最优停止档={best_level}"
        ),
    }
