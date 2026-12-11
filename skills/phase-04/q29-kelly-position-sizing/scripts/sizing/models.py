"""
sizing.models —— 五类仓位规则的参考实现（与 references/math-model.md 逐式对应）

设计约束
--------
* 所有 ``h`` 定义为 **合约名义价值 / 开仓前账户权益**，不是界面杠杆、不是保证金占用率。
* 本层**不做任何门控**。理论仓位 -> 门控 -> 成交 的分层在 ``sizing.risk`` 与 ``sizing.engine``。
* 每个求解都返回残差与边界标记，供报告层断言；不允许"只给公式不给残差"。

全部数值与 ``references/math-model.md`` §C 的公开算例一致（见 tests/test_math.py）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np

EPS = 1e-300
FEAS_EPS = 0.9999          # 1 + h*x > 0 的可行域收缩系数


# --------------------------------------------------------------------------- #
# KL 与最坏分布
# --------------------------------------------------------------------------- #
def kl_divergence(q: Sequence[float], p: Sequence[float]) -> float:
    """KL(q || p)，忽略 q==0 的项。"""
    q = np.asarray(q, dtype=float)
    p = np.asarray(p, dtype=float)
    m = q > 0
    return float(np.sum(q[m] * (np.log(q[m]) - np.log(p[m]))))


def _log_softmax(a: np.ndarray) -> np.ndarray:
    a = a - a.max()
    e = np.exp(a)
    return e / e.sum()


def _tilt(x: np.ndarray, logp: np.ndarray, theta: float) -> np.ndarray:
    """p(theta) ∝ p_hat * exp(-theta * x)。"""
    return _log_softmax(logp - theta * x)


@dataclass
class WorstCase:
    p: np.ndarray
    eta: float
    kl: float
    degenerate: bool = False       # True: 最坏分布为点质量 / 未达内点


def worst_case_p(h: float, x: np.ndarray, p_hat: np.ndarray, delta: float,
                 max_iter: int = 200) -> WorstCase:
    """固定 h 时的最坏概率 p* = argmin E_p[log(1+hx)] s.t. KL(p||p_hat) <= delta。

    p* ∝ p_hat * exp(-ell/eta)，eta 由 KL 约束定。用 log-sum-exp 避免溢出。
    h=0 或 delta=0 时最坏分布不唯一 / 退化为 p_hat，调用方必须自行处理。
    """
    x = np.asarray(x, dtype=float)
    p_hat = np.asarray(p_hat, dtype=float)
    logp = np.log(np.maximum(p_hat, EPS))

    if delta <= 0 or h == 0:
        return WorstCase(p=p_hat.copy(), eta=float("inf"), kl=0.0, degenerate=True)

    ell = np.log1p(h * x)
    lo, hi = 1e-12, 1e12
    for _ in range(max_iter):
        eta = np.sqrt(lo * hi)
        q = _log_softmax(logp - ell / eta)
        if kl_divergence(q, p_hat) < delta:
            hi = eta
        else:
            lo = eta
        if hi / lo - 1.0 < 1e-13:
            break
    eta = np.sqrt(lo * hi)
    q = _log_softmax(logp - ell / eta)
    k = kl_divergence(q, p_hat)
    # 点质量情形：最坏分布已在 argmin 处饱和，KL 达不到 delta
    degenerate = bool(k < delta - 1e-9)
    return WorstCase(p=q, eta=eta, kl=k, degenerate=degenerate)


def worst_case_value(h: float, x: np.ndarray, p_hat: np.ndarray, delta: float) -> float:
    """W(h) = min_p E_p[log(1+hx)]。"""
    wc = worst_case_p(h, x, p_hat, delta)
    return float(np.sum(wc.p * np.log1p(h * x)))


def worst_case_grad(h: float, x: np.ndarray, p_hat: np.ndarray, delta: float) -> float:
    """W'(h)，包络定理。h=0 处最坏分布不唯一，此式不可用（返回次梯度区间外的值）。"""
    wc = worst_case_p(h, x, p_hat, delta)
    return float(np.sum(wc.p * x / (1.0 + h * x)))


# --------------------------------------------------------------------------- #
# 求解结果容器
# --------------------------------------------------------------------------- #
@dataclass
class SolveResult:
    h: float
    status: str                     # ok | zero_growth | at_cap | infeasible | degenerate
    dW: float = 0.0                 # 一阶条件残差（应 ≈ 0）
    kl_residual: float = 0.0        # |KL - delta|
    prob_sum_residual: float = 0.0
    degenerate: bool = False
    note: str = ""


def _h_max(x: np.ndarray, cap: float) -> float:
    x_min = float(np.min(x))
    feas = FEAS_EPS / (-x_min) if x_min < 0 else cap
    return float(min(cap, feas))


# --------------------------------------------------------------------------- #
# 经典 Kelly / 分数 Kelly
# --------------------------------------------------------------------------- #
def kelly_h(x: Sequence[float], p: Sequence[float], cap: float) -> SolveResult:
    """maximize sum p ln(1+hx) s.t. 0<=h<=cap。目标关于 h 凹。"""
    x = np.asarray(x, dtype=float)
    p = np.asarray(p, dtype=float)
    hmax = _h_max(x, cap)
    if hmax <= 0:
        return SolveResult(h=0.0, status="infeasible")

    def f(h: float) -> float:
        return float(np.sum(p * x / (1.0 + h * x)))

    if f(0.0) <= 0.0:
        return SolveResult(h=0.0, status="zero_growth", dW=f(0.0))

    if f(hmax) > 0.0:
        return SolveResult(h=hmax, status="at_cap", dW=f(hmax))

    lo, hi = 0.0, hmax
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f(mid) > 0.0:
            lo = mid
        else:
            hi = mid
    h = 0.5 * (lo + hi)
    return SolveResult(h=h, status="ok", dW=f(h))


def fractional_kelly(h_kelly: float, gamma: float) -> float:
    """h_FK = gamma * h_K，0<=gamma<=1。缩仓只允许在此处生效一次。"""
    if not 0.0 <= gamma <= 1.0:
        raise ValueError(f"gamma must be in [0,1], got {gamma}")
    return float(gamma * h_kelly)


# --------------------------------------------------------------------------- #
# KL 分布鲁棒 Kelly
# --------------------------------------------------------------------------- #
def drk_h(x: Sequence[float], p_hat: Sequence[float], delta: float,
          cap: float) -> SolveResult:
    """h_DRK = argmax_h min_{p in U_delta} sum_j p_j ln(1+h x_j)。

    W 在可行域内凹（math-model.md §B 的支撑函数论证），故 W' 单减，二分即全局最优。
    delta >= delta_crit 时 h=0 是唯一最优。
    """
    x = np.asarray(x, dtype=float)
    p_hat = np.asarray(p_hat, dtype=float)
    hmax = _h_max(x, cap)

    # h -> 0+ 的稳健方向导数 = min_{p in U} E_p[x]
    if delta <= 0:
        res = kelly_h(x, p_hat, cap)
        return SolveResult(h=res.h, status=res.status, dW=res.dW,
                           note="delta=0 退化为经验 Kelly")

    d0 = min_mean_over_ball(x, p_hat, delta)
    if d0 <= 0:
        return SolveResult(h=0.0, status="zero_growth", dW=d0,
                           note=f"delta={delta} >= delta_crit，稳健最坏均值 <=0")

    def g(h: float) -> float:
        return worst_case_grad(h, x, p_hat, delta)

    g_cap = g(hmax)
    if g_cap > 0:
        return SolveResult(h=hmax, status="at_cap", dW=g_cap)

    lo, hi = 1e-12, hmax
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if g(mid) > 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-14:
            break
    h = 0.5 * (lo + hi)

    wc = worst_case_p(h, x, p_hat, delta)
    return SolveResult(
        h=h, status="ok", dW=g(h),
        kl_residual=abs(wc.kl - delta) if not wc.degenerate else 0.0,
        prob_sum_residual=abs(float(np.sum(wc.p)) - 1.0),
        degenerate=wc.degenerate,
    )


def min_mean_over_ball(x: Sequence[float], p_hat: Sequence[float],
                       delta: float, max_iter: int = 200) -> float:
    """min_{p: KL<=delta} E_p[x] —— 决定 h_DRK 是否为正。"""
    x = np.asarray(x, dtype=float)
    p_hat = np.asarray(p_hat, dtype=float)
    logp = np.log(np.maximum(p_hat, EPS))
    if delta <= 0:
        return float(np.sum(p_hat * x))

    lo, hi = 0.0, 1e12
    for _ in range(max_iter):
        theta = 0.5 * (lo + hi)
        q = _tilt(x, logp, theta)
        if kl_divergence(q, p_hat) < delta:
            lo = theta
        else:
            hi = theta
    q = _tilt(x, logp, 0.5 * (lo + hi))
    return float(np.sum(q * x))


def delta_crit(x: Sequence[float], p_hat: Sequence[float],
               max_iter: int = 300) -> float:
    """使 h_DRK 由正转零的临界 KL 半径：E_{p*}[x]=0 时的 KL。"""
    x = np.asarray(x, dtype=float)
    p_hat = np.asarray(p_hat, dtype=float)
    logp = np.log(np.maximum(p_hat, EPS))

    def mean(theta: float) -> float:
        return float(np.sum(_tilt(x, logp, theta) * x))

    if mean(0.0) <= 0:
        return 0.0
    if mean(1e6) > 0:
        return float("inf")
    lo, hi = 0.0, 1e6
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        if mean(mid) > 0:
            lo = mid
        else:
            hi = mid
    q = _tilt(x, logp, 0.5 * (lo + hi))
    return kl_divergence(q, p_hat)


def reachable_radius(x: Sequence[float], p_hat: Sequence[float]) -> float:
    """本目标下 KL 球的可达半径上界 = -ln(p_hat[argmin x])。

    注意：这不是单纯形极值 -ln(min_j p_hat_j)。把质量推到非 argmin 箱不会
    进一步降低目标，故那样的半径对本问题是不可达的。
    """
    x = np.asarray(x, dtype=float)
    p_hat = np.asarray(p_hat, dtype=float)
    j = int(np.argmin(x))
    return float(-np.log(max(p_hat[j], EPS)))


def simplex_max_kl(p_hat: Sequence[float]) -> float:
    """单纯形上可达到的最大 KL = -ln(min_j p_hat_j)。仅供对照，不是本目标的上界。"""
    return float(-np.log(max(np.min(np.asarray(p_hat, dtype=float)), EPS)))


@dataclass
class DeltaCurve:
    delta: np.ndarray
    h: np.ndarray
    delta_crit: float
    h_kelly: float
    inner_width: float          # h 落在 (0, h_K) 内部的 delta 区间宽度
    calibration_ref: float      # (k-1)/(2n) 参考量级
    robust: bool                # width >= 2 * calibration_ref


def delta_curve(x: Sequence[float], p_hat: Sequence[float], cap: float,
                n_train: int, grid: Optional[Sequence[float]] = None,
                n_points: int = 41) -> DeltaCurve:
    """h_DRK(delta) 单调不增曲线 + delta_crit + 灵敏度判据（必须交付项）。"""
    x = np.asarray(x, dtype=float)
    p_hat = np.asarray(p_hat, dtype=float)
    k = len(x)
    hk = kelly_h(x, p_hat, cap).h
    dc = delta_crit(x, p_hat)

    if grid is None:
        upper = dc if np.isfinite(dc) and dc > 0 else reachable_radius(x, p_hat)
        grid = np.linspace(0.0, upper, n_points)

    hs = []
    for d in grid:
        hs.append(drk_h(x, p_hat, float(d), cap).h)

    calib = (k - 1) / (2.0 * max(n_train, 1))
    # 内部解区间：0 < h < h_K
    inside = [(d, h) for d, h in zip(grid, hs) if 1e-12 < h < hk - 1e-12]
    width = 0.0
    if inside:
        width = float(inside[-1][0] - inside[0][0])
    return DeltaCurve(
        delta=np.asarray(grid), h=np.asarray(hs), delta_crit=float(dc),
        h_kelly=float(hk), inner_width=width, calibration_ref=float(calib),
        robust=bool(width > 0.0 and width >= 2.0 * calib),
    )


# --------------------------------------------------------------------------- #
# 破产上限与两类基准
# --------------------------------------------------------------------------- #
def ruin_cap(kappa: float, x_stress: float) -> float:
    """h_ruin = kappa / |x_stress|。与经验支撑无关，KL 球不能替代它。"""
    if x_stress >= 0:
        raise ValueError("x_stress must be negative")
    return float(kappa / abs(x_stress))


def model_cap(leverage_cap: float, kappa: float, x_stress: float) -> float:
    """h_model_cap = min(交易所可得杠杆对应上限, h_ruin)。"""
    return float(min(leverage_cap, ruin_cap(kappa, x_stress)))


def fixed_risk_h(r_budget: float, d: float, c: float, g: float) -> float:
    """h_FR = r / (d + c + g)。无可执行止损时仅为事前风险预算代理。"""
    denom = d + c + g
    if denom <= 0:
        raise ValueError("d+c+g must be positive")
    return float(r_budget / denom)


def vol_target_h(sigma_target: float, sigma_hat_unit: float,
                 cap: Optional[float] = None) -> float:
    """h_VOL = sigma_target / sigma_hat。

    sigma_target 与 sigma_hat 必须同口径（同采样频率、同年化）。
    sigma_hat=0 或不可靠时封顶/停用，不得除零。
    """
    if sigma_hat_unit <= 0:
        return 0.0
    h = sigma_target / sigma_hat_unit
    if cap is not None:
        h = min(h, cap)
    return float(h)


# --------------------------------------------------------------------------- #
# 训练期分布估计
# --------------------------------------------------------------------------- #
def make_bins(x: Sequence[float], k: int, edges: Optional[Sequence[float]] = None,
              smoothing: str = "add_alpha", alpha: float = 1.0):
    """固定分箱 + 平滑。返回 (centers, p_hat, edges, zero_mass_bins)。

    零权重箱在 KL 球下永远得不到正概率，必须显式平滑或单列压力情景。
    """
    x = np.asarray(x, dtype=float)
    if edges is None:
        qs = np.linspace(0, 100, k + 1)[1:-1]
        edges = np.percentile(x, qs) if k > 1 else np.array([])
    edges = np.asarray(edges, dtype=float)
    idx = np.digitize(x, edges)
    counts = np.bincount(idx, minlength=k).astype(float)
    centers = np.zeros(k)
    for j in range(k):
        m = idx == j
        centers[j] = x[m].mean() if m.any() else np.nan
    # 空箱用边界中点补齐，保证 x 向量有限
    if np.isnan(centers).any():
        lo = x.min()
        hi = x.max()
        span = (hi - lo) if hi > lo else 1.0
        half = span / (2 * k)
        for j in range(k):
            if np.isnan(centers[j]):
                centers[j] = lo + span * (j + 0.5) / k - half
    if smoothing == "add_alpha":
        p_hat = (counts + alpha) / (counts.sum() + alpha * k)
    elif smoothing == "none":
        p_hat = counts / counts.sum()
    else:
        raise ValueError(f"unknown smoothing {smoothing}")
    return centers, p_hat, edges, counts == 0
