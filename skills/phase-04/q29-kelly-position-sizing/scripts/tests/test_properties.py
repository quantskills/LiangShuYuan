"""
test_properties.py —— 不依赖特定样本的**性质测试**

上一组 test_math.py 只在文档给的那一个分布上验证（k=3、δ=0.01、一个 h）。
本组换 200+ 组随机输入，检验实现是否满足数学上必然成立的**性质**，
以及是否与独立求解器 / 解析解一致。

这些测试才真正说明"实现是对的"，而不是"实现和文档抄得一样"。
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:                      # scipy 只用于"独立求解器交叉验证"两项测试
    from scipy.optimize import minimize, minimize_scalar
    HAS_SCIPY = True
except ImportError:       # 干净环境没装 scipy 时跳过，而不是整体失败
    HAS_SCIPY = False


class SkipTest(Exception):
    pass


def _need_scipy():
    if not HAS_SCIPY:
        raise SkipTest("需要 scipy（pip install -r requirements-dev.txt）")

from sizing import models as M  # noqa: E402

RNG = np.random.default_rng(20261104)


def rand_instance(k=None, n=None, delta=None):
    """随机收益分布：至少一个负值、至少一个正值，保证非退化。"""
    k = k or int(RNG.integers(2, 9))
    x = np.sort(RNG.normal(0, 0.04, k))
    x[0] = -abs(x[0]) - 1e-3
    x[-1] = abs(x[-1]) + 1e-3
    p = RNG.dirichlet(np.ones(k) * 2.0)
    return x, p, (delta if delta is not None else float(RNG.uniform(0.001, 0.05)))


# --------------------------------------------------------------------------- #
def test_kelly_closed_form_binary():
    """k=2 有解析解：h* = -(p·x1 + q·x2)/(x1·x2)。与二分实现必须一致。"""
    for _ in range(60):
        x1 = RNG.uniform(0.005, 0.15)
        x2 = -RNG.uniform(0.005, 0.15)
        p = RNG.uniform(0.05, 0.95)
        x = np.array([x1, x2])
        pr = np.array([p, 1 - p])
        closed = -(pr[0] * x1 + pr[1] * x2) / (x1 * x2)
        got = M.kelly_h(x, pr, cap=1e6).h
        if closed <= 0:
            assert got == 0.0
        else:
            assert abs(got - closed) < 1e-7 * max(1.0, abs(closed)), (got, closed)


def test_kelly_matches_grid_search():
    """目标函数打表寻优（与二分法独立的搜索方式）。"""
    _need_scipy()
    for _ in range(40):
        x, p, _ = rand_instance()
        hmax = 0.9999 / max(-x.min(), 1e-12)
        r = minimize_scalar(lambda h: -np.sum(p * np.log1p(h * x)),
                            bounds=(1e-12, hmax * 0.999),
                            method="bounded", options={"xatol": 1e-12})
        grid_h = r.x
        got = M.kelly_h(x, p, cap=hmax * 0.999).h
        assert abs(got - grid_h) < 1e-7 * max(1.0, grid_h), (got, grid_h)


def test_first_order_condition_everywhere():
    """解处 W'(h)=0（或落在边界）。"""
    for _ in range(40):
        x, p, d = rand_instance()
        r = M.drk_h(x, p, d, cap=50.0)
        if r.status == "ok":
            assert abs(r.dW) < 1e-7, r.dW
            assert r.kl_residual < 1e-8, r.kl_residual
            assert r.prob_sum_residual < 1e-12


def test_inner_problem_matches_independent_optimizer():
    """最坏分布用 SLSQP 独立求解，目标值必须与解析 p* 一致。"""
    _need_scipy()
    for _ in range(15):
        x, p, d = rand_instance(k=int(RNG.integers(3, 6)))
        h = float(RNG.uniform(0.2, 3.0))
        if 1 + h * x.min() <= 0:
            continue
        ell = np.log1p(h * x)

        def obj(q):
            return float(q @ ell)

        cons = [{"type": "eq", "fun": lambda q: q.sum() - 1.0},
                {"type": "ineq", "fun": lambda q: d - M.kl_divergence(q, p)}]
        res = minimize(obj, p.copy(), method="SLSQP", bounds=[(0, 1)] * len(p),
                       constraints=cons, options={"ftol": 1e-12, "maxiter": 500})
        if not res.success:
            continue
        wc = M.worst_case_p(h, x, p, d)
        assert abs(obj(wc.p) - obj(res.x)) < 1e-6, (obj(wc.p), obj(res.x))


def test_drk_never_exceeds_kelly():
    """分布鲁棒只会缩小仓位，不可能放大。"""
    for _ in range(40):
        x, p, d = rand_instance()
        hk = M.kelly_h(x, p, cap=50.0).h
        hd = M.drk_h(x, p, d, cap=50.0).h
        assert hd <= hk + 1e-9, (hd, hk)


def test_drk_zero_iff_robust_mean_nonpositive():
    """h_DRK>0 当且仅当 KL 球内最坏均值 > 0。"""
    for _ in range(40):
        x, p, d = rand_instance()
        m = M.min_mean_over_ball(x, p, d)
        hd = M.drk_h(x, p, d, cap=50.0).h
        if m > 1e-9:
            assert hd > 0, (m, hd)
        elif m < -1e-9:
            assert hd == 0.0, (m, hd)


def test_scale_invariance():
    """收益同乘 c>0 时，最优仓位应乘 1/c（h·|x| 不变）。这是结构性不变量。"""
    for _ in range(30):
        x, p, d = rand_instance()
        c = float(RNG.uniform(0.1, 10.0))
        h1 = M.kelly_h(x, p, cap=1e3).h
        h2 = M.kelly_h(x * c, p, cap=1e3).h
        if h1 > 0:
            assert abs(h1 * x.min() - h2 * c * x.min()) < 1e-6, (h1, h2, c)
        d1 = M.drk_h(x, p, d, cap=1e3).h
        d2 = M.drk_h(x * c, p, d, cap=1e3).h
        assert abs(d1 - d2 * c) < 1e-6 * max(1.0, d1), (d1, d2, c)


def test_permutation_invariance():
    """同时打乱 (x,p) 的顺序，结果不应变。可抓出顺序依赖/硬编码类 bug。"""
    for _ in range(25):
        x, p, d = rand_instance()
        perm = RNG.permutation(len(x))
        assert abs(M.kelly_h(x, p, cap=50.0).h - M.kelly_h(x[perm], p[perm], cap=50.0).h) < 1e-9
        assert abs(M.drk_h(x, p, d, 50.0).h - M.drk_h(x[perm], p[perm], d, 50.0).h) < 1e-7


def test_concavity_numerically():
    """W(h) 二阶差分非正（凹性），支撑函数论证的数值侧证。"""
    for _ in range(10):
        x, p, d = rand_instance(k=4)
        hs = np.linspace(0.05, 1.5, 60)
        w = np.array([M.worst_case_value(h, x, p, d) for h in hs])
        d2 = np.diff(w, 2)
        assert np.all(d2 <= 1e-6), d2.max()


def test_delta_crit_consistency():
    """δ_crit 处最坏均值应为 0；δ 略大则 h=0。"""
    for _ in range(20):
        x, p, _ = rand_instance(k=3)
        dc = M.delta_crit(x, p)
        if not np.isfinite(dc) or dc <= 0:
            continue
        assert abs(M.min_mean_over_ball(x, p, dc)) < 1e-6
        assert M.drk_h(x, p, dc * 1.02, cap=50.0).h == 0.0


def test_kl_residual_across_grid():
    """任意 δ 下内层都必须精确落在约束面上（未退化时）。"""
    x, p, _ = rand_instance(k=5)
    for d in np.linspace(1e-4, 0.03, 12):
        wc = M.worst_case_p(0.8, x, p, d)
        if not wc.degenerate:
            assert abs(wc.kl - d) < 1e-8, (d, wc.kl)


# --------------------------------------------------------------------------- #
def main() -> int:
    fails, skips = 0, 0
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except SkipTest as e:
            skips += 1
            print(f"  SKIP  {name}  ({e})")
        except Exception:
            fails += 1
            print(f"  FAIL  {name}")
            traceback.print_exc()
    ok = len(tests) - fails - skips
    print(f"\n{ok}/{len(tests)} passed, {skips} skipped, {fails} failed")
    if not HAS_SCIPY:
        print("提示：未安装 scipy，2 项独立求解器交叉验证被跳过。")
        print("      pip install -r requirements-dev.txt 可启用。")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
