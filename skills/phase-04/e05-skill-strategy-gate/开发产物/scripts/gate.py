# -*- coding: utf-8 -*-
import re
"""
策略放行协议 · 检测器引擎（skill-strategy-gate）

作用：策略上线前的三态门禁 —— 放行(pass) / 拒绝(reject) / 证据不足(insufficient)
针对 6 类交易策略硬伤做检测，每个检测"回到原证据"，输出 {检查项, 状态, 证据}。

6 类硬伤：
  1. 前视偏差   —— 信号时点 == 成交时点，且用当日收盘价假设当日成交
  2. 统计不显著 —— t < 1.96 或 p > 0.05
  3. 忽略交易成本 —— 年化超额 <= 换手 × 双边成本
  4. 过拟合     —— 样本内牛、样本外崩（落差过大）
  5. 幸存者偏差 —— 回测池只含"现在还活着"的股票，剔除退市股
  6. 数据泄漏   —— 用全样本标准化等未来统计量
"""

# ============ 6 个检测器 ============


def _time_rank(t):
    """把时点字符串解析成可比较的序数：偏移量×10 + 日内时段(开盘0/收盘1)。
    'T日收盘'→1, 'T+1日开盘'→10, 'T+0'→0, 'T+1日收盘'→11。无法解析返回 None。"""
    if t is None:
        return None
    s = str(t)
    m = re.search(r"T\+?(\d*)", s)
    if m is None:
        return None
    off = int(m.group(1)) if m.group(1) else 0
    phase = 1 if ("收盘" in s or "close" in s.lower()) else 0
    return off * 10 + phase


def check_lookahead(s):
    """前视偏差：①信号时点晚于成交时点（未来函数）②信号=成交且用收盘价。"""
    st, tt = s.get("signal_time"), s.get("trade_time")
    if st is None or tt is None:
        return "insufficient", "前视偏差", "缺 signal_time/trade_time 字段，无法判断"
    sr, tr = _time_rank(st), _time_rank(tt)
    if sr is None or tr is None:
        return "insufficient", "前视偏差", \
            "无法解析 signal_time(%s)/trade_time(%s) 的时序关系" % (st, tt)
    if sr > tr:
        return "reject", "前视偏差", \
            "信号时点(%s)晚于成交时点(%s)，用未来信息交易" % (st, tt)
    if sr == tr and s.get("price_used") == "close":
        return "reject", "前视偏差", \
            "信号时点(%s)与成交时点(%s)相同，且用 %s 价假设当日成交，实际无法成交" % (st, tt, s.get("price_used"))
    return "pass", "前视偏差", "信号时点(%s)不晚于成交时点(%s)，可成交" % (st, tt)


def check_significance(s):
    """统计显著性：t < 1.96 或 p > 0.05 视为不显著（逐项列证据，不谎报）。"""
    t, p = s.get("t_stat"), s.get("p_value")
    if t is None or p is None:
        return "insufficient", "统计显著性", "缺 t_stat/p_value 字段，无法判断"
    reasons = []
    if t < 1.96:
        reasons.append("t=%.2f < 1.96" % t)
    if p > 0.05:
        reasons.append("p=%.3f > 0.05" % p)
    if reasons:
        return "reject", "统计不显著", "收益可能来自运气：%s" % "；".join(reasons)
    return "pass", "统计显著性", "t=%.2f >= 1.96 且 p=%.3f <= 0.05，统计显著" % (t, p)


def check_cost(s):
    """交易成本：年化超额 vs 换手 × 双边成本。"""
    ann, turn, cost = s.get("annual_excess"), s.get("turnover"), s.get("cost_per_side")
    if ann is None or turn is None or cost is None:
        return "insufficient", "交易成本", "缺 annual_excess/turnover/cost_per_side 字段，无法判断"
    drag = turn * cost * 2  # 双边
    if ann <= drag:
        return "reject", "忽略交易成本", \
            "年化超额 %.1f%% <= 换手成本 %.1f%%（换手 %.0fx × 双边成本 %.1f%%），超额不够付手续费" % (ann * 100, drag * 100, turn, drag * 100)
    return "pass", "交易成本", "年化超额 %.1f%% > 换手成本 %.1f%%，成本可控" % (ann * 100, drag * 100)


def check_overfit(s):
    """过拟合：样本内外收益落差过大（落差 >30% 即标，样本外转负为强信号）。"""
    ins, oos = s.get("in_sample"), s.get("oos")
    if ins is None or oos is None:
        return "insufficient", "过拟合", "缺 in_sample/oos 字段，无法判断"
    gap = ins - oos
    if ins > 0 and gap > 0.30:
        tail = "，样本外转负" if oos < 0 else ""
        return "reject", "过拟合", \
            "样本内 %.1f%% vs 样本外 %.1f%%，落差 %.1f%%（>30%%）%s，样本内高估" % (ins * 100, oos * 100, gap * 100, tail)
    return "pass", "过拟合", "样本内 %.1f%% / 样本外 %.1f%%，落差 %.1f%%，无显著落差" % (ins * 100, oos * 100, gap * 100)


def check_survivorship(s):
    """幸存者偏差：回测池是否含退市股。"""
    has = s.get("universe_has_delisted")
    if has is None:
        return "insufficient", "幸存者偏差", "未声明 universe_has_delisted，无法判断"
    if not has:
        return "reject", "幸存者偏差", "回测池只含'现在还活着'的股票，剔除退市股，高估收益"
    return "pass", "幸存者偏差", "回测池含退市股，无幸存者偏差"


def check_leakage(s):
    """数据泄漏：特征缩放是否用了未来统计量。"""
    scaling = s.get("scaling")
    if scaling is None:
        return "insufficient", "数据泄漏", "未声明 scaling 方式，无法判断"
    if scaling == "full_sample":
        return "reject", "数据泄漏", "用全样本标准化，使用了未来统计量"
    if scaling in ("rolling", "expanding", "none"):
        return "pass", "数据泄漏", "缩放方式(%s)只用历史信息，无泄漏" % scaling
    return "insufficient", "数据泄漏", "未知缩放方式(%s)" % scaling


CHECKS = [check_lookahead, check_significance, check_cost, check_overfit, check_survivorship, check_leakage]


def gate(strategy):
    """三态门禁：返回 (status, 诊断列表)。status ∈ {pass, reject, insufficient}。"""
    findings = []
    has_reject = False
    has_insufficient = False
    for c in CHECKS:
        st, rule, ev = c(strategy)
        if st == "reject":
            has_reject = True
        if st == "insufficient":
            has_insufficient = True
        findings.append({"check": rule, "status": st, "evidence": ev})
    if has_reject:
        return "reject", findings
    if has_insufficient:
        return "insufficient", findings
    return "pass", findings


# ============ 冻结案例集（测试集，先冻结不中途改） ============

DEFECTS = [
    {"name": "缺陷1-前视偏差", "signal_time": "T日收盘", "trade_time": "T日收盘", "price_used": "close",
     "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.30, "turnover": 3, "cost_per_side": 0.0015,
     "in_sample": 0.35, "oos": 0.20, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "缺陷2-统计不显著", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 1.2, "p_value": 0.23, "annual_excess": 0.10, "turnover": 2, "cost_per_side": 0.0015,
     "in_sample": 0.15, "oos": 0.12, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "缺陷3-忽略成本", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.1, "p_value": 0.03, "annual_excess": 0.05, "turnover": 50, "cost_per_side": 0.002,
     "in_sample": 0.08, "oos": 0.06, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "缺陷4-过拟合", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.0, "p_value": 0.04, "annual_excess": 0.20, "turnover": 2, "cost_per_side": 0.0015,
     "in_sample": 0.45, "oos": -0.08, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "缺陷5-幸存者偏差", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.4, "p_value": 0.02, "annual_excess": 0.25, "turnover": 2, "cost_per_side": 0.0015,
     "in_sample": 0.30, "oos": 0.18, "universe_has_delisted": False, "scaling": "rolling"},
    {"name": "缺陷6-数据泄漏", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.8, "p_value": 0.005, "annual_excess": 0.40, "turnover": 2, "cost_per_side": 0.0015,
     "in_sample": 0.42, "oos": 0.35, "universe_has_delisted": True, "scaling": "full_sample"},
]

NORMALS = [
    {"name": "正常1", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.20, "turnover": 4, "cost_per_side": 0.0015,
     "in_sample": 0.22, "oos": 0.18, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "正常2", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.1, "p_value": 0.03, "annual_excess": 0.15, "turnover": 5, "cost_per_side": 0.001,
     "in_sample": 0.17, "oos": 0.14, "universe_has_delisted": True, "scaling": "expanding"},
    {"name": "正常3", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.7, "p_value": 0.008, "annual_excess": 0.18, "turnover": 3, "cost_per_side": 0.0015,
     "in_sample": 0.20, "oos": 0.16, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "正常4", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.2, "p_value": 0.02, "annual_excess": 0.12, "turnover": 6, "cost_per_side": 0.001,
     "in_sample": 0.14, "oos": 0.11, "universe_has_delisted": True, "scaling": "rolling"},
]


def run_validation():
    """验证检出率（召回）与误伤率（误报）。"""
    det_correct = sum(1 for d in DEFECTS if gate(d)[0] == "reject")
    fp = sum(1 for n in NORMALS if gate(n)[0] != "pass")
    print("===== 冻结基线验证 =====")
    print("缺陷检出率(召回): %d/%d = %.0f%%" % (det_correct, len(DEFECTS), det_correct / len(DEFECTS) * 100))
    print("误伤率(误报):     %d/%d = %.0f%%" % (fp, len(NORMALS), fp / len(NORMALS) * 100))
    print("")
    print("--- 缺陷案例命中详情 ---")
    for d in DEFECTS:
        st, finds = gate(d)
        rejects = [f for f in finds if f["status"] == "reject"]
        print("%s -> %s" % (d["name"], st))
        for r in rejects:
            print("    [%s] %s" % (r["check"], r["evidence"]))
    print("")
    print("--- 正常案例（应全部 pass）---")
    for n in NORMALS:
        st, _ = gate(n)
        print("%s -> %s" % (n["name"], st))


# ============ 修复后案例（缺陷修复版，复检应放行） ============

FIXED_CASES = [
    {"name": "修复版1-改T+1成交", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.30, "turnover": 3, "cost_per_side": 0.0015,
     "in_sample": 0.35, "oos": 0.20, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "修复版2-补足样本显著性", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.10, "turnover": 2, "cost_per_side": 0.0015,
     "in_sample": 0.15, "oos": 0.12, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "修复版3-降换手", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.1, "p_value": 0.03, "annual_excess": 0.05, "turnover": 2, "cost_per_side": 0.002,
     "in_sample": 0.08, "oos": 0.06, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "修复版4-补样本外验证", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.0, "p_value": 0.04, "annual_excess": 0.20, "turnover": 2, "cost_per_side": 0.0015,
     "in_sample": 0.25, "oos": 0.18, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "修复版5-纳入退市股", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.4, "p_value": 0.02, "annual_excess": 0.25, "turnover": 2, "cost_per_side": 0.0015,
     "in_sample": 0.30, "oos": 0.18, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "修复版6-改滚动缩放", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.8, "p_value": 0.005, "annual_excess": 0.40, "turnover": 2, "cost_per_side": 0.0015,
     "in_sample": 0.42, "oos": 0.35, "universe_has_delisted": True, "scaling": "rolling"},
]


def run_repair_recheck():
    """修复后复检闭环：缺陷→拒绝→修复→复检→放行。"""
    print("===== 修复后复检闭环 =====")
    ok = True
    for defect, fixed in zip(DEFECTS, FIXED_CASES):
        d_st, _ = gate(defect)
        f_st, _ = gate(fixed)
        closed = (d_st == "reject" and f_st == "pass")
        ok = ok and closed
        print("%s → 拒绝 → 修复 → %s → %s  %s" % (
            defect["name"], fixed["name"], f_st, "✓闭环" if closed else "✗未闭环"))
    print("修复后复检闭环: %d/%d 完成" % (sum(1 for d, f in zip(DEFECTS, FIXED_CASES) if gate(d)[0] == "reject" and gate(f)[0] == "pass"), len(DEFECTS)))
    return ok


# ============ 边界缺陷案例集（漏报验证：临界缺陷不应被误放行） ============
# 与标准 6 缺陷的区别：数值紧贴阈值（t=1.95 vs 1.96）、或等价表述（T+0），
# 是"肉眼/粗检容易放过"的临界缺陷。漏报（假阴性）= 缺陷被误判为 pass。

EDGE_DEFECTS = [
    {"name": "边界缺陷-统计临界", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 1.95, "p_value": 0.051, "annual_excess": 0.30, "turnover": 3, "cost_per_side": 0.0015,
     "in_sample": 0.25, "oos": 0.20, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "边界缺陷-成本临界", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.06, "turnover": 20, "cost_per_side": 0.0015,
     "in_sample": 0.25, "oos": 0.20, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "边界缺陷-过拟合临界", "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
     "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.30, "turnover": 3, "cost_per_side": 0.0015,
     "in_sample": 0.31, "oos": -0.01, "universe_has_delisted": True, "scaling": "rolling"},
    {"name": "边界缺陷-前视等价表述", "signal_time": "T+0", "trade_time": "T+0", "price_used": "close",
     "t_stat": 2.5, "p_value": 0.01, "annual_excess": 0.30, "turnover": 3, "cost_per_side": 0.0015,
     "in_sample": 0.25, "oos": 0.20, "universe_has_delisted": True, "scaling": "rolling"},
]


def run_miss_validation():
    """漏报验证（假阴性）：临界缺陷是否被误放行。返回是否零漏报。"""
    missed = [d for d in EDGE_DEFECTS if gate(d)[0] != "reject"]
    print("===== 漏报验证（边界缺陷） =====")
    print("漏报(假阴性): %d/%d = %.0f%%" % (len(missed), len(EDGE_DEFECTS), len(missed) / len(EDGE_DEFECTS) * 100))
    for d in EDGE_DEFECTS:
        st, finds = gate(d)
        rejects = [f for f in finds if f["status"] == "reject"]
        print("%s -> %s" % (d["name"], st))
        for r in rejects:
            print("    [%s] %s" % (r["check"], r["evidence"]))
    return len(missed) == 0


# ============ 真实案例集（真实回测验证：非 seed 合成） ============
# 来源：前序作业 skill-lhb-seat-classifier/生产产物/回测报告.txt（8.5 个月、9890 股次实测）
#       + skill-strategy-scoring/开发产物/策略打分示例_龙虎榜策略.md（六维评分 D 级否决）
# 已知答案：龙虎榜「机构+游资共振」跟榜策略被独立证伪（D 级否决），
#          核心缺陷 = 统计不显著（|t|=1.75 < 1.96，p=0.0806 > 0.05）+ 无样本外。

REAL_CASES = [
    {
        "name": "真实-龙虎榜机构游资共振跟榜策略",
        "signal_time": "T日收盘",       # 龙虎榜盘后披露（T日收盘后）
        "trade_time": "T+1日开盘",      # 回测报告原文：T+1 开盘价买入
        "price_used": "open",
        "t_stat": 1.747,                # 回测报告：共振 T+5 t=-1.747
        "p_value": 0.0806,              # 回测报告：p=0.0806
        "annual_excess": 0.175,         # 单次超额 +0.35% × 50 轮/年 ≈ +17.5% 毛超额
        "turnover": 50,                 # 50 轮/年（策略打分示例：按 50 轮/年复利）
        "cost_per_side": 0.00125,       # 佣金万2.5 + 印花税千1 均摊 ≈ 0.125%
        "in_sample": -0.0098,           # T+5 单次 -0.98%
        "oos": None,                    # 无样本外（策略打分示例明示）
        "universe_has_delisted": None,  # 回测报告未声明，诚实标注无法判断
        "scaling": "none",              # 事件驱动跟榜，无因子缩放
    },
]


def run_real_case_validation():
    """真实案例验证：检测器在真实回测策略上，输出与真实证伪结论一致的判定。
    返回是否全部命中（真实缺陷策略被拒绝）。"""
    print("===== 真实案例验证（非 seed 合成） =====")
    for r in REAL_CASES:
        st, finds = gate(r)
        rejects = [f for f in finds if f["status"] == "reject"]
        insuff = [f for f in finds if f["status"] == "insufficient"]
        print("%s -> %s" % (r["name"], st))
        for f in rejects:
            print("    [拒绝·%s] %s" % (f["check"], f["evidence"]))
        for f in insuff:
            print("    [证据不足·%s] %s" % (f["check"], f["evidence"]))
    return all(gate(r)[0] == "reject" for r in REAL_CASES)


if __name__ == "__main__":
    run_validation()
    print("")
    run_miss_validation()
    print("")
    run_repair_recheck()
    print("")
    run_real_case_validation()
