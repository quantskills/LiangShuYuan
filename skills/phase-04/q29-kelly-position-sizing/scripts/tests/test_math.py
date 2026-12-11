"""
test_math.py —— 锁定 references/math-model.md §C 的全部公开数值

零依赖：既可用 ``python tests/test_math.py`` 直接跑，也可在被安装时用 pytest 收集。
任何一条断言失败，都说明文档与实现已经不一致。
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sizing import models as M  # noqa: E402

X = np.array([-0.02, 0.01, 0.03])
P = np.array([0.4, 0.3, 0.3])
DELTA = 0.01


class approx:
    """极简 pytest.approx 替代。"""

    def __init__(self, expected, abs=1e-9, rel=None):
        self.expected = np.asarray(expected, dtype=float)
        self.abs = abs
        self.rel = rel

    def __eq__(self, other):
        other = np.asarray(other, dtype=float)
        if other.shape != self.expected.shape:
            return False
        tol = self.abs + (self.rel or 0) * np.abs(self.expected)
        return bool(np.all(np.abs(other - self.expected) <= tol))

    def __bool__(self):
        return True

    def __repr__(self):
        return f"approx({self.expected}, abs={self.abs}, rel={self.rel})"


# --------------------------------------------------------------------------- #
def test_kelly_matches_documented():
    r = M.kelly_h(X, P, cap=50)
    assert r.status == "ok"
    assert r.h == approx(9.1921689071, abs=1e-9), r.h
    assert abs(r.dW) < 1e-9


def test_drk_matches_documented():
    r = M.drk_h(X, P, DELTA, cap=50)
    assert r.h == approx(2.36084678, abs=1e-7), r.h
    assert abs(r.dW) < 1e-8
    assert r.kl_residual < 1e-10
    assert r.prob_sum_residual < 1e-12


def test_worst_case_probabilities_match_documented():
    wc = M.worst_case_p(2.36084678, X, P, DELTA)
    assert approx([0.46579408, 0.28436516, 0.24984076], abs=1e-8) == wc.p, wc.p
    assert wc.kl == approx(DELTA, abs=1e-10)


def test_delta_crit_matches_documented():
    assert M.delta_crit(X, P) == approx(0.018084, abs=1e-6), M.delta_crit(X, P)


def test_reachable_radius_is_not_simplex_max():
    """可达半径 = -ln(p[argmin x]) = 0.9163，而非 -ln(min p) = 1.2040。"""
    assert M.reachable_radius(X, P) == approx(0.9162907, abs=1e-6)
    assert M.simplex_max_kl(P) == approx(1.2039728, abs=1e-6)
    assert M.reachable_radius(X, P) < M.simplex_max_kl(P)


def test_cost_sensitivity():
    """10bp 口径误差 -> 仓位变动 26%：双边费用必须写进 x。"""
    for bp, expected in [(0, 9.19), (5, 8.00), (10, 6.83), (20, 4.52)]:
        r = M.kelly_h(X - bp * 1e-4, P, cap=50)
        assert r.h == approx(expected, abs=0.01), (bp, r.h)


def test_ruin_cap():
    assert M.ruin_cap(0.5, -0.10) == approx(5.0, abs=1e-12)
    assert M.model_cap(10.0, 0.5, -0.10) == approx(5.0, abs=1e-12)
    try:
        M.ruin_cap(0.5, 0.10)
    except ValueError:
        pass
    else:
        raise AssertionError("x_stress 必须为负")


def test_worst_case_loss_at_kelly():
    """h_K=9.19 时最坏单笔亏损 18.38% 权益；-10.88% 跳空即归零。"""
    h = M.kelly_h(X, P, cap=50).h
    assert h * 0.02 == approx(0.183843, abs=1e-5)
    assert 1.0 / h == approx(0.108788, abs=1e-5)


def test_drk_monotone_nonincreasing():
    cur = M.delta_curve(X, P, cap=50, n_train=100, n_points=25)
    assert np.all(np.diff(cur.h) <= 1e-9)
    assert cur.h[0] == approx(cur.h_kelly, rel=1e-9)
    assert cur.h[-1] == approx(0.0, abs=1e-9)


def test_delta_zero_is_kelly():
    r = M.drk_h(X, P, 0.0, cap=50)
    assert r.h == approx(M.kelly_h(X, P, cap=50).h, rel=1e-9)


def test_drk_goes_zero_beyond_crit():
    dc = M.delta_crit(X, P)
    assert M.drk_h(X, P, dc * 1.01, cap=50).h == 0.0


def test_nonconcavity_counterexample():
    """凹函数逐点下确界不一定凹：min(h, -h) = -|h|。"""
    h = np.linspace(-1, 1, 101)
    g = np.minimum(h, -h)
    assert not np.all(np.diff(g, 2) >= -1e-12)


def test_neg_log_convex():
    """-ln(1+h x) 关于 h 凸（支撑函数论证的前提之一）。"""
    h = np.linspace(0.001, 5, 200)
    for xi in (-0.02, 0.01, 0.03):
        f = -np.log1p(h * xi)
        assert np.all(np.diff(f, 2) >= -1e-10), xi


def test_vol_target_guards_zero():
    assert M.vol_target_h(0.3, 0.0) == 0.0
    assert M.vol_target_h(0.3, 0.3) == approx(1.0, abs=1e-12)


def test_fixed_risk_formula():
    assert M.fixed_risk_h(0.01, 0.02, 0.001, 0.0) == approx(0.01 / 0.021, abs=1e-12)


def test_fractional_kelly_bounds():
    assert M.fractional_kelly(2.0, 0.5) == approx(1.0, abs=1e-12)
    try:
        M.fractional_kelly(2.0, 1.5)
    except ValueError:
        pass
    else:
        raise AssertionError("gamma 越界必须报错")


def test_bins_handle_zero_mass():
    """零权重箱必须被平滑，否则 KL 球永远给不了它概率。"""
    x = np.array([-0.01, -0.01, 0.02, 0.02, 0.03])
    centers, p_hat, edges, zero = M.make_bins(x, 5, smoothing="add_alpha", alpha=1.0)
    assert np.all(p_hat > 0)
    assert len(centers) == 5
    assert np.all(np.isfinite(centers))


def test_gate_collapse_warning():
    """把 r/(d+c) 当通用门控会把 K 与 DRK 截成同一值（§D 的病理）。"""
    from sizing.risk import Contract, GateConfig, size_order

    c = Contract(symbol="X", im_rate=0.10, mmr=0.005, leverage_cap=10.0,
                 qty_step=0.001, min_qty=0.001, min_notional=5.0)
    g = GateConfig(external_risk_budget_enabled=True, external_r=0.01,
                   external_d=0.02, external_c=0.001, external_g=0.0,
                   account_cap=100.0, margin_buffer=10.0, mark_stress_pct=0.5)
    a = size_order(9.19, 1.0, 1e6, 50000.0, c, g)
    b = size_order(2.36, 1.0, 1e6, 50000.0, c, g)
    assert a.h_executed == approx(b.h_executed, abs=1e-12)
    assert a.binding == "external_risk_budget" or a.reason == "external_risk_budget"


def test_aggregate_cap_binds():
    """并发信号必须被聚合约束压缩：Σh <= account_cap。"""
    from sizing.risk import GateConfig, allocate_concurrent

    g = GateConfig(account_cap=2.0, allocation="pro_rata")
    hs = allocate_concurrent([1.5, 1.5, 1.5], equity=100.0, prices=[1, 1, 1],
                             contracts_mul=[1, 1, 1], existing_notional=0.0, cfg=g)
    assert abs(sum(hs) - 2.0) < 1e-9, hs


# --------------------------------------------------------------------------- #
def main() -> int:
    fails = 0
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except Exception:
            fails += 1
            print(f"  FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - fails}/{len(tests)} passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
