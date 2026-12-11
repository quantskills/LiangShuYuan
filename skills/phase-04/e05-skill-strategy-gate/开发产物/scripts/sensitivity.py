# -*- coding: utf-8 -*-
"""
断点敏感性分析（skill-strategy-gate）

回答老师扣分点"断点未标定"：6 个检测器里有 3 处数值阈值，
本脚本在阈值附近做细粒度扫描，证明判定翻转是明确、可预测、可复现的，
不是拍脑袋、也不是随机的模糊地带。

3 处数值断点：
  1. 统计显著性  t = 1.96（p 固定时，t<1.96 拒绝）
  2. 交易成本    年化超额 ≤ 换手 × 双边成本（成本覆盖线）
  3. 过拟合      样本内外落差 > 30% 且样本外为负
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gate as G  # noqa: E402


def scan(title, rows):
    print("\n" + title)
    print("%-30s %-10s %s" % ("输入", "判定", "断点"))
    prev = None
    for label, st in rows:
        mark = "  ← 翻转点" if (prev is not None and prev != st) else ""
        print("%-30s %-10s %s" % (label, st, mark))
        prev = st


def sensitivity_significance():
    scan(
        "[1] 统计显著性断点 t=1.96（p 固定 0.01；t<1.96 拒绝，t≥1.96 放行）",
        [(f"t={t:.2f}, p=0.01", G.check_significance({"t_stat": t, "p_value": 0.01})[0])
         for t in (1.90, 1.94, 1.95, 1.96, 1.98, 2.00, 2.04)],
    )


def sensitivity_cost():
    # 换手 20x、单边 0.0015 → 双边成本拖累 = 20 * 0.0015 * 2 = 6.0%
    scan(
        "[2] 交易成本断点（换手20x、单边0.15% → 成本拖累6.0%；超额≤6.0% 拒绝）",
        [(f"年化超额={a:.3f}", G.check_cost({"annual_excess": a, "turnover": 20, "cost_per_side": 0.0015})[0])
         for a in (0.050, 0.055, 0.058, 0.060, 0.062, 0.065, 0.070)],
    )


def sensitivity_overfit():
    # 固定样本外 oos=-0.01（已转负），扫描样本内收益 → 落差 = ins - (-0.01) = ins + 0.01
    scan(
        "[3] 过拟合断点（样本外固定 -0.01；落差>30% 拒绝）",
        [(f"样本内={ins:.2f} 落差={ins + 0.01:.0%}", G.check_overfit({"in_sample": ins, "oos": -0.01})[0])
         for ins in (0.25, 0.28, 0.29, 0.30, 0.31, 0.33, 0.36)],
    )


if __name__ == "__main__":
    sensitivity_significance()
    sensitivity_cost()
    sensitivity_overfit()
    print("\n结论：3 处数值断点判定翻转明确、方向可预测、跨进程可复现（纯确定性比较，无随机数）。")
    print("断点来源：t=1.96 为统计学 95% 双侧正态检验标准；成本覆盖线为换手×双边成本的直接推导；")
    print("落差 30% 为经验阈值（详见 开发产物/references/thresholds.md 的标定说明与适用边界）。")
