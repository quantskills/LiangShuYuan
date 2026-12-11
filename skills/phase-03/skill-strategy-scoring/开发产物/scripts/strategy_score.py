# -*- coding: utf-8 -*-
"""
策略打分引擎 —— 六维评分卡（纯函数，零第三方依赖，仅标准库）

给一个交易策略的"体检报告"：输入回测指标，输出
  1) 六维得分（0-100）
  2) 加权综合分（0-100）
  3) 评级 A/B/C/D
  4) 一句话诊断（可解释、可复核）

六维与权重（量化业界通行，可自行覆盖 WEIGHTS）：
  收益质量   20%   —— 年化收益 / 年化超额 / Calmar(收益回撤比)
  风险控制   20%   —— 最大回撤 / 夏普 / 年化波动
  稳定性     15%   —— 胜率 / 盈亏比 / 最大连亏
  统计显著性 15%   —— t值 / p值 / 样本量 / 样本外
  稳健性     15%   —— 分年度一致性 / 参数敏感性
  容量与成本 15%   —— 换手率 / 成本敏感度 / 容量上限

用法：
  from strategy_score import score_strategy, format_report
  result = score_strategy({...指标dict...})
  print(format_report(result))
"""
from __future__ import annotations

WEIGHTS = {
    "收益质量": 0.20,
    "风险控制": 0.20,
    "稳定性": 0.15,
    "统计显著性": 0.15,
    "稳健性": 0.15,
    "容量与成本": 0.15,
}

# 定性字段 → 分数映射
QUAL = {
    "out_sample": {"无": 0, "单段": 45, "多段": 85},
    "param_sensitivity": {"敏感": 15, "中等": 55, "稳健": 90},
    "turnover": {"极高": 15, "高": 40, "中": 65, "低": 85},
    "capacity": {"小": 30, "中": 65, "大": 90},
}


def _pw(x, points):
    """分段线性插值，越界截断。points = [(x0,y0),(x1,y1),...] 按 x 升序。"""
    if x <= points[0][0]:
        return points[0][1]
    for i in range(len(points) - 1):
        x0, y0 = points[i]
        x1, y1 = points[i + 1]
        if x <= x1:
            return y0 + (x - x0) / (x1 - x0) * (y1 - y0)
    return points[-1][1]


def _clip(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


# ---------- 各维度打分 ----------

def score_return_quality(m):
    ann = m.get("ann_return", 0.0)          # 年化收益（小数，如 0.30=30%）
    excess = m.get("ann_excess", 0.0)       # 年化超额收益
    calmar = m.get("calmar", 0.0)           # 年化收益 / 最大回撤
    s1 = _clip(_pw(ann, [(-0.30, 0), (0.0, 40), (0.15, 65), (0.30, 80), (0.50, 95)]))
    s2 = _clip(_pw(excess, [(-0.15, 5), (0.0, 50), (0.10, 75), (0.25, 90), (0.40, 95)]))
    s3 = _clip(_pw(calmar, [(-1.0, 5), (0.0, 40), (0.5, 55), (1.0, 65), (2.0, 80), (4.0, 95)]))
    return (s1 + s2 + s3) / 3, [s1, s2, s3]


def score_risk(m):
    dd = m.get("max_drawdown", -0.20)       # 最大回撤（负值，如 -0.35）
    sharpe = m.get("sharpe", 0.0)
    vol = m.get("volatility", 0.30)
    s1 = _clip(_pw(dd, [(-0.60, 0), (-0.40, 20), (-0.25, 45), (-0.15, 70), (-0.08, 85), (0.0, 100)]))
    s2 = _clip(_pw(sharpe, [(-1.0, 5), (0.0, 40), (1.0, 60), (2.0, 80), (3.0, 95)]))
    s3 = _clip(_pw(vol, [(0.05, 90), (0.10, 80), (0.20, 60), (0.35, 35), (0.50, 15)]))
    return (s1 + s2 + s3) / 3, [s1, s2, s3]


def score_stability(m):
    wr = m.get("win_rate", 0.45)
    pf = m.get("profit_factor", 1.0)
    mcl = m.get("max_consec_loss", 8)
    s1 = _clip(_pw(wr, [(0.30, 15), (0.40, 40), (0.50, 60), (0.60, 78), (0.70, 92)]))
    s2 = _clip(_pw(pf, [(0.50, 15), (1.0, 50), (1.5, 68), (2.0, 80), (3.0, 92)]))
    s3 = _clip(_pw(mcl, [(3, 85), (5, 65), (8, 45), (12, 25), (20, 5)]))
    return (s1 + s2 + s3) / 3, [s1, s2, s3]


def score_significance(m):
    t = abs(m.get("t_stat", 0.0))
    p = m.get("p_value", 1.0)
    n = m.get("n_samples", 0)
    out = m.get("out_sample", "无")
    s1 = _clip(_pw(t, [(1.0, 15), (1.96, 50), (3.0, 70), (5.0, 85), (10.0, 95)]))
    s2 = _clip(_pw(p, [(0.001, 90), (0.01, 70), (0.05, 50), (0.1, 40), (0.5, 5)]))
    s3 = _clip(_pw(n, [(100, 25), (500, 55), (1000, 68), (3000, 82), (10000, 95)]))
    s4 = QUAL["out_sample"].get(out, 0)
    return (s1 + s2 + s3 + s4) / 4, [s1, s2, s3, s4]


def score_robustness(m):
    yc = m.get("year_consistency", 0.5)     # 正收益年度占比（小数）
    ps = m.get("param_sensitivity", "中等")
    s1 = _clip(_pw(yc, [(0.0, 5), (0.4, 30), (0.6, 55), (0.8, 78), (1.0, 95)]))
    s2 = QUAL["param_sensitivity"].get(ps, 55)
    return (s1 + s2) / 2, [s1, s2]


def score_capacity(m):
    to = m.get("turnover", "中")
    cs = m.get("cost_sensitivity", 0.7)     # 扣成本后收益 / 毛收益
    cap = m.get("capacity", "中")
    s1 = QUAL["turnover"].get(to, 65)
    s2 = _clip(_pw(cs, [(0.0, 5), (0.3, 30), (0.6, 60), (0.8, 80), (1.0, 92)]))
    s3 = QUAL["capacity"].get(cap, 65)
    return (s1 + s2 + s3) / 3, [s1, s2, s3]


# ---------- 评级与诊断 ----------

def _rating(total):
    if total >= 80:
        return "A", "可进入实盘候选池，建议小资金验证"
    if total >= 70:
        return "B", "可继续研究，补齐样本外与成本检验"
    if total >= 55:
        return "C", "需针对性改进，暂不建议实盘"
    return "D", "否决/证伪，不建议投入"


def _diagnose(m, total):
    lines = []
    ann = m.get("ann_return", 0.0)
    if ann < -0.10:
        lines.append("年化收益 %.0f%% 为负，长期持有必亏" % (ann * 100))
    elif ann < 0.05:
        lines.append("年化收益仅 %.0f%%，扣成本后大概率归零" % (ann * 100))
    t = abs(m.get("t_stat", 0.0))
    if t < 1.96:
        lines.append("|t|=%.2f 未达 1.96，收益不显著，大概率靠运气" % t)
    p = m.get("p_value", 1.0)
    if p > 0.05:
        lines.append("p=%.3f>0.05，无法拒绝'无超额收益'原假设" % p)
    wr = m.get("win_rate", 0.0)
    if wr < 0.45:
        lines.append("胜率 %.0f%% 偏低，追高型信号典型特征" % (wr * 100))
    cs = m.get("cost_sensitivity", 1.0)
    if cs < 0.5:
        lines.append("成本敏感度 %.0f%%，超额不足以覆盖交易成本" % (cs * 100))
    if not lines:
        lines.append("指标整体健康，未发现明显硬伤")
    return lines


# ---------- 主入口 ----------

def score_strategy(metrics):
    dims = {
        "收益质量": score_return_quality(metrics),
        "风险控制": score_risk(metrics),
        "稳定性": score_stability(metrics),
        "统计显著性": score_significance(metrics),
        "稳健性": score_robustness(metrics),
        "容量与成本": score_capacity(metrics),
    }
    dim_score = {k: v[0] for k, v in dims.items()}
    total = sum(dim_score[k] * WEIGHTS[k] for k in WEIGHTS)
    total = _clip(total)
    rating, verdict = _rating(total)
    return {
        "name": metrics.get("name", "未命名策略"),
        "description": metrics.get("description", ""),
        "dimensions": dim_score,
        "total": total,
        "rating": rating,
        "verdict": verdict,
        "diagnosis": _diagnose(metrics, total),
    }


def format_report(res):
    L = []
    L.append("=" * 46)
    L.append("策略体检报告 ｜ %s" % res["name"])
    L.append("=" * 46)
    if res["description"]:
        L.append("说明：%s" % res["description"])
    L.append("")
    L.append("综合评分：%.1f / 100  评级：%s" % (res["total"], res["rating"]))
    L.append("结论：%s" % res["verdict"])
    L.append("")
    L.append("【六维得分】")
    for k in WEIGHTS:
        L.append("  %-6s  权重 %2.0f%%  得分 %5.1f" % (k, WEIGHTS[k] * 100, res["dimensions"][k]))
    L.append("")
    L.append("【诊断】")
    for d in res["diagnosis"]:
        L.append("  - " + d)
    return "\n".join(L)


if __name__ == "__main__":
    # 默认跑一个"理想策略"样例，演示用法
    demo = {
        "name": "演示：多因子中性策略",
        "ann_return": 0.22, "ann_excess": 0.12, "calmar": 1.8,
        "max_drawdown": -0.12, "sharpe": 1.6, "volatility": 0.14,
        "win_rate": 0.56, "profit_factor": 1.7, "max_consec_loss": 5,
        "t_stat": 3.2, "p_value": 0.002, "n_samples": 3000, "out_sample": "多段",
        "year_consistency": 0.8, "param_sensitivity": "稳健",
        "turnover": "中", "cost_sensitivity": 0.75, "capacity": "大",
    }
    print(format_report(score_strategy(demo)))
