"""
sizing.estimator —— 训练/验证/测试拆分、统计检验与敞口匹配

补齐评审指出的方法缺口：
  * H0 边际检验：先用区块 bootstrap 检验 ``E[x] <= 0``，再谈仓位优化。
  * 功效分析：给定样本量能识别的增长差异下界（MDE），避免"检验不出差异却宣称无差异"。
  * 等风险匹配：把 FR/VOL/FK 缩放到与 DRK 同一事前风险，否则增长比较只是在比杠杆。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np


# --------------------------------------------------------------------------- #
# 拆分与泄漏防护
# --------------------------------------------------------------------------- #
def purge_embargo(trades: Sequence[dict], cutoff: str, embargo_days: float = 0.0,
                  timestamp_key: str = "exit_time") -> list[dict]:
    """只保留在 ``cutoff`` 之前**已结算**的交易，并剔除 embargo 窗口内的交易。

    标签按退出完成时间进入训练集（SKILL.md Step 3），避免用未结算交易估计参数。
    """
    import pandas as pd

    cut = pd.Timestamp(cutoff, tz="UTC") if pd.Timestamp(cutoff).tz is None else pd.Timestamp(cutoff)
    emb = pd.Timedelta(days=embargo_days)
    out = []
    for t in trades:
        ts = t.get(timestamp_key)
        if not ts:
            continue
        stamp = pd.Timestamp(ts)
        if stamp.tz is None:
            stamp = stamp.tz_localize("UTC")
        if stamp <= cut - emb:
            out.append(t)
    return out


# --------------------------------------------------------------------------- #
# 增长指标
# --------------------------------------------------------------------------- #
def annual_log_growth(equity: Sequence[float], timestamps: Sequence) -> float:
    """365 * ln(E_end/E_start) / calendar_days（24/7 合约、无外部现金流）。"""
    import pandas as pd

    if len(equity) < 2:
        return 0.0
    e0, e1 = float(equity[0]), float(equity[-1])
    if e0 <= 0 or e1 <= 0:
        return float("-inf")
    days = (pd.Timestamp(timestamps[-1]) - pd.Timestamp(timestamps[0])).total_seconds() / 86400.0
    if days <= 0:
        return 0.0
    return float(365.0 * np.log(e1 / e0) / days)


def max_drawdown(equity: Sequence[float]) -> float:
    e = np.asarray(equity, dtype=float)
    if e.size == 0:
        return 0.0
    peak = np.maximum.accumulate(e)
    return float(np.max(1.0 - np.divide(e, peak, out=np.zeros_like(e), where=peak > 0)))


def drawdown_duration(equity: Sequence[float], timestamps: Sequence) -> float:
    import pandas as pd

    e = np.asarray(equity, dtype=float)
    peak = np.maximum.accumulate(e)
    in_dd = e < peak - 1e-12
    best, cur_start = 0.0, None
    for i, flag in enumerate(in_dd):
        if flag and cur_start is None:
            cur_start = i
        elif not flag and cur_start is not None:
            dt = (pd.Timestamp(timestamps[i]) - pd.Timestamp(timestamps[cur_start])).total_seconds() / 86400.0
            best = max(best, dt)
            cur_start = None
    if cur_start is not None:
        dt = (pd.Timestamp(timestamps[-1]) - pd.Timestamp(timestamps[cur_start])).total_seconds() / 86400.0
        best = max(best, dt)
    return float(best)


def tail_cvar(returns: Sequence[float], level: float = 0.05) -> float:
    r = np.asarray(returns, dtype=float)
    if r.size == 0:
        return 0.0
    q = np.quantile(r, level)
    tail = r[r <= q]
    return float(tail.mean()) if tail.size else float(q)


# --------------------------------------------------------------------------- #
# 区块 Bootstrap
# --------------------------------------------------------------------------- #
def _draw_block_indices(n: int, block: int, rng: np.random.Generator) -> np.ndarray:
    n_blocks = int(np.ceil(n / block))
    starts = rng.integers(0, max(n - block + 1, 1), size=n_blocks)
    idx = np.concatenate([np.arange(s, min(s + block, n)) for s in starts])
    return idx[:n]


def block_bootstrap_ci(values: Sequence[float], stat=np.mean, block: int = 5,
                       reps: int = 2000, alpha: float = 0.05,
                       seed: int = 0) -> tuple[float, float, float]:
    """保留时间相关性的区块 bootstrap 置信区间（百分位法）。"""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size < 3:
        return (float("nan"), float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    point = float(stat(v))
    samples = np.empty(reps)
    for b in range(reps):
        idx = _draw_block_indices(v.size, block, rng)
        samples[b] = stat(v[idx])
    lo, hi = np.quantile(samples, [alpha / 2, 1 - alpha / 2])
    return point, float(lo), float(hi)


def paired_growth_diff(equity_a: Sequence[float], equity_b: Sequence[float],
                       timestamps: Sequence, block: int = 5, reps: int = 2000,
                       alpha: float = 0.05, seed: int = 0) -> dict:
    """同一测试时间轴上 A - B 的年化对数增长差及区块 bootstrap 区间。

    对日对数收益的配对差做区块重抽样，避免用重叠交易当作独立样本。
    """
    import pandas as pd

    idx = pd.to_datetime(list(timestamps))
    sa = pd.Series(np.asarray(equity_a, float), index=idx).resample("1D").last().ffill()
    sb = pd.Series(np.asarray(equity_b, float), index=idx).resample("1D").last().ffill()
    a = np.r_[float(equity_a[0]), sa.to_numpy(float)]
    b = np.r_[float(equity_b[0]), sb.to_numpy(float)]
    valid = np.isfinite(a).all() and np.isfinite(b).all() and (a > 0).all() and (b > 0).all()
    if not valid or len(sa) < 3:
        return {"diff": float("nan"), "lo": float("nan"), "hi": float("nan"),
                "reps": reps, "block": block, "n_days": len(sa),
                "status": "insufficient" if valid else "nonpositive_or_invalid_equity"}
    d = np.diff(np.log(a)) - np.diff(np.log(b))
    days = max((idx[-1] - idx[0]).total_seconds() / 86400.0, 1.0)
    scale = 365.0 / days
    rng = np.random.default_rng(seed)
    point = float(np.sum(d) * scale)
    samples = np.empty(reps)
    for b in range(reps):
        ii = _draw_block_indices(d.size, block, rng)
        samples[b] = float(np.sum(d[ii]) * scale)
    lo, hi = np.quantile(samples, [alpha / 2, 1 - alpha / 2])
    return {"diff": point, "lo": float(lo), "hi": float(hi),
            "reps": reps, "block": block, "n_days": int(d.size)}


# --------------------------------------------------------------------------- #
# 边际存在性检验与功效
# --------------------------------------------------------------------------- #
def edge_test(x: Sequence[float], block: int = 5, reps: int = 2000,
              seed: int = 0) -> dict:
    """H0: E[x] <= 0。区块 bootstrap 下的单边 p 值。

    这是仓位研究的前置门槛：若信号本身没有可辨识边际，任何 Kelly 仓位都在
    给噪声加杠杆，DRK 的"稳健"只是把错误的赌注下小一点。
    """
    v = np.asarray(x, dtype=float)
    v = v[np.isfinite(v)]
    n = v.size
    if n < 3:
        return {"mean": float("nan"), "p_value": float("nan"), "n": n,
                "verdict": "insufficient"}
    mean = float(np.mean(v))
    sd = float(np.std(v, ddof=1))
    se = sd / np.sqrt(n) if n > 1 else float("inf")
    t_stat = mean / se if se > 0 else float("inf")

    rng = np.random.default_rng(seed)
    centred = v - mean                      # 施加 H0：均值为 0
    count = 0
    for _ in range(reps):
        idx = _draw_block_indices(n, block, rng)
        m = float(np.mean(centred[idx]))
        if m >= mean:
            count += 1
    p = (count + 1) / (reps + 1)
    return {"mean": mean, "t_stat": float(t_stat), "p_value": float(p), "n": n,
            "se": float(se), "verdict": "edge_detected" if p < 0.05 else "no_edge"}


def _z(p: float) -> float:
    """标准正态分位数，用标准库实现，避免为两个数拉一个 scipy 依赖。"""
    from statistics import NormalDist

    return NormalDist().inv_cdf(p)


def mde(sigma: float, n: int, alpha: float = 0.05, power: float = 0.8) -> float:
    """最小可检出效应（双侧近似）：(z_{1-a/2} + z_{power}) * sigma / sqrt(n)。"""
    if n <= 0 or sigma <= 0:
        return float("inf")
    z = _z(1 - alpha / 2) + _z(power)
    return float(z * sigma / np.sqrt(n))


def required_n(sigma: float, effect: float, alpha: float = 0.05,
               power: float = 0.8) -> int:
    if effect <= 0:
        return 10 ** 9
    z = _z(1 - alpha / 2) + _z(power)
    return int(np.ceil((z * sigma / effect) ** 2))


# --------------------------------------------------------------------------- #
# 等风险匹配
# --------------------------------------------------------------------------- #
@dataclass
class MatchResult:
    gamma: float
    mean_h_model: float
    mean_h_target: float
    gamma_fk: float


def exposure_match(h_model: Sequence[float], h_target: Sequence[float],
                   lo: float = 0.0, hi: float = 1.0) -> MatchResult:
    """gamma* = argmin |mean h_model(gamma) - mean h_target|，仅验证期拟合。

    h_model(gamma) = gamma * h_raw。返回的 gamma 必须在测试期冻结。
    """
    m = np.asarray(h_model, dtype=float)
    t = np.asarray(h_target, dtype=float)
    m = m[np.isfinite(m)]
    t = t[np.isfinite(t)]
    if m.size == 0 or t.size == 0:
        return MatchResult(1.0, float("nan"), float("nan"), 1.0)
    target = float(np.mean(t))
    base = float(np.mean(m))
    if base <= 0:
        return MatchResult(1.0, base, target, 1.0)
    gamma = float(np.clip(target / base, lo, hi))
    return MatchResult(gamma=gamma, mean_h_model=base * gamma,
                       mean_h_target=target, gamma_fk=gamma)


def risk_match_calibrate(h_by_model: dict, risk_by_model: dict,
                         reference: str) -> dict:
    """以 reference 模型的平均预测风险为目标，给每个模型一个缩放系数。

    这是把"增长比较"从"杠杆比较"里拆出来的关键步骤：缩放后各模型的
    事前风险相同，增长差异才归因于规则形状而非规模。
    """
    ref_risk = float(np.mean(risk_by_model[reference]))
    out = {}
    for name, risk in risk_by_model.items():
        r = float(np.mean(risk))
        out[name] = float(ref_risk / r) if r > 0 else 1.0
    return out
