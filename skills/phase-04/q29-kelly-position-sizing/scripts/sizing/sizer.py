"""
sizing.sizer —— 滚动（walk-forward）估计与五法仓位

铁律：每个决策时点只用**已结算**交易（exit_time <= decision_time - embargo）。
refit 由已完成交易数触发，估计器不缓存未来信息。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import models as M
from .risk import Contract
from .sample_policy import TrainingLabel, utc

MODELS = ["fixed_risk", "vol_target", "kelly", "fractional_kelly", "kl_robust_kelly"]
SHORT = {"fixed_risk": "FR", "vol_target": "VOL", "kelly": "K",
         "fractional_kelly": "FK", "kl_robust_kelly": "DRK"}


class WalkForwardSizer:
    def __init__(self, cfg: dict, contract: Contract, embargo_days: float = 1.0,
                 freeze_at=None):
        self.cfg = cfg
        self.contract = contract
        self.mp = cfg["model_params"]
        self.embargo = pd.Timedelta(days=embargo_days)
        self.freeze_at = None
        if freeze_at is not None:
            self.freeze_at = pd.Timestamp(freeze_at)
            if self.freeze_at.tz is None:
                self.freeze_at = self.freeze_at.tz_localize("UTC")
        self.train_start = utc(cfg["experiment"]["training_window"]["start"])
        self.train_end = utc(cfg["experiment"]["training_window"]["end"])
        self.embargo = pd.Timedelta(hours=cfg["experiment"].get("embargo_hours", embargo_days * 24))
        self.k = int(self.mp["kl_binning"]["bins"])
        self.cap = M.model_cap(
            cfg["account"]["max_notional_leverage"],
            self.mp["ruin_cap"]["kappa"], self.mp["ruin_cap"]["x_stress"])
        if self.mp.get("kelly_model_cap"):
            self.cap = min(self.cap, float(self.mp["kelly_model_cap"]))
        self.min_train = int(self.mp.get("min_train_trades", 25))
        self.last_solve: dict = {}

    # ------------------------------------------------------------------ #
    def fit(self, hist: tuple[TrainingLabel, ...]) -> dict | None:
        if len(hist) < self.min_train:
            return None
        x = np.array([t.x for t in hist], dtype=float)
        centers, p_hat, edges, zero_bins = M.make_bins(
            x, self.k, smoothing=self.mp["kl_binning"].get("smoothing", "add_alpha"),
            alpha=float(self.mp["kl_binning"].get("alpha", 1.0)))
        holds = [(t.available_at - t.entry_time).total_seconds() / 86400.0 for t in hist]
        hold_days = max(float(np.mean(holds)), 1e-6)
        sigma_trade = float(np.std(x, ddof=1)) if x.size > 1 else 0.0
        return {
            "x": x, "centers": centers, "p_hat": p_hat, "edges": edges,
            "binned_mean": float(np.sum(centers * p_hat)),
            "binned_mean_gap": float(np.sum(centers * p_hat) - x.mean()),
            "zero_bins": int(zero_bins.sum()), "n": int(x.size),
            "sigma_trade": sigma_trade,
            "sigma_annual": sigma_trade * np.sqrt(365.0 / hold_days),
            "hold_days": hold_days, "mean_x": float(x.mean()),
        }

    def params_at(self, decision_time, all_unit: list[dict]) -> dict | None:
        # Legacy callers may still request a fit as of a training decision.
        from .sample_policy import training_snapshot
        end = min(self.train_end, self.freeze_at or self.train_end, utc(decision_time))
        hist, _ = training_snapshot(all_unit, all_unit, (self.train_start, end), self.embargo)
        return self.fit(hist)

    # ------------------------------------------------------------------ #
    def sizes(self, sig: dict, params: dict | None) -> dict:
        out = {m: 0.0 for m in MODELS}
        if params is None:
            return out
        ext = self.cfg["gate"]["external_risk_budget"]
        r = float(ext["per_trade_budget"] or 0.01)
        c = float(ext["cost_buffer_default"] or 0.001)
        g = float(ext["buffer_default"] or 0.0)
        d = float(sig.get("stop_pct") or ext["stop_distance_default"] or 0.02)
        out["fixed_risk"] = M.fixed_risk_h(r, d, c, g)

        vt = self.mp.get("volatility_target_annual")
        if vt:
            out["vol_target"] = M.vol_target_h(float(vt), params["sigma_annual"], self.cap)

        # K/FK 与 DRK 必须用**同一分布**，否则 δ=0 时 DRK≠K，K−DRK 的差异
        # 会把“分箱误差”误读成“鲁棒机制的增量”。默认 binned；raw 仅作诊断。
        basis = str(self.mp.get("kelly_distribution", "binned")).lower()
        if basis == "raw":
            centers = np.asarray(params["x"], dtype=float)
            p_hat = np.full(centers.size, 1.0 / max(centers.size, 1))
        else:
            centers = np.asarray(params["centers"], dtype=float)
            p_hat = np.asarray(params["p_hat"], dtype=float)

        kr = M.kelly_h(centers, p_hat, self.cap)
        out["kelly"] = kr.h
        gam = self.mp.get("fraction_kelly_selected")
        gamma = 0.5 if gam is None else float(gam)
        out["fractional_kelly"] = M.fractional_kelly(kr.h, gamma)

        # h->0+ 时 Kelly 的一阶条件就是 mean(x)。若**原始**经验均值 <= 0，
        # 则 h=0 是精确最优解，与分箱平滑无关（平滑会把负边际抹成正的）。
        if params["mean_x"] <= 0:
            out["kelly"] = 0.0
            out["fractional_kelly"] = 0.0
            dr = M.SolveResult(h=0.0, status="zero_growth",
                               note="raw mean(x)<=0，h=0 为精确最优")
        else:
            de = self.mp.get("robust_kl_radius_selected")
            delta = 0.002 if de is None else float(de)
            dr = M.drk_h(centers, p_hat, delta, self.cap)
        out["kl_robust_kelly"] = dr.h
        self.last_solve = {"kelly": kr, "drk": dr}
        return out


def size_all(sizer: WalkForwardSizer, signals: list[dict], snapshot: tuple[TrainingLabel, ...]):
    """对每个信号产出五法理论仓位 + 该时点的事前波动。"""
    h = {m: {} for m in MODELS}
    sigma, n_train = {}, {}
    params = sizer.fit(snapshot)
    if signals and params and min(s["signal_time"] for s in signals) < sizer.train_end:
        raise ValueError("冻结训练快照只可用于训练结束后的决策")
    for s in signals:
        sizes = sizer.sizes(s, params)
        for m in MODELS:
            h[m][s["signal_id"]] = sizes[m]
        sigma[s["signal_id"]] = params["sigma_trade"] if params else 0.0
        n_train[s["signal_id"]] = params["n"] if params else 0
    return h, sigma, n_train
