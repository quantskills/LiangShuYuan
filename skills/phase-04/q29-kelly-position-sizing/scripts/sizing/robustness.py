"""Replay implementation cost shocks and training estimation error."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from . import estimator as est
from . import models as M
from .matching import assess_pair, execution_risk, scaled_sizes
from .sizer import MODELS, SHORT, WalkForwardSizer, size_all


def _outcome(result):
    equity = [row["equity"] for row in result.equity]
    timestamps = [row["timestamp_utc"] for row in result.equity]
    return {
        "growth": est.annual_log_growth(equity, timestamps),
        "mdd": est.max_drawdown(equity),
        "liq": result.meta["liquidations"],
        "bankrupt": bool(result.meta["bankruptcies"]),
    }


def run_robustness(cfg, contract, signals, snapshot, replay, curve, cap,
                   *, seed, scales, sigma, base_h, match, caps, skip=False):
    if skip:
        return {"skipped": True}

    def simulate(model, h, additional_cost=0.0):
        scaled = scaled_sizes(h, scales[model], caps[model])
        return replay(model, scaled, additional_cost)

    def risk_summary(result, reference):
        risk = execution_risk(result, signals, sigma)
        ref_risk = execution_risk(reference, signals, sigma)
        status, error = assess_pair(result, risk, reference, ref_risk)
        return {"risk": risk, "match_error": error, "match_status": status}

    shocks = []
    for basis in ("execution", "estimate"):
        for bps in (0.0, 3.0, 10.0):
            h = base_h
            if bps and basis == "estimate":
                shifted = tuple(replace(t, x=t.x - 2 * bps * 1e-4) for t in snapshot)
                h, _, _ = size_all(WalkForwardSizer(cfg, contract), signals, shifted)
            results = {m: simulate(m, h[m], bps if basis == "execution" else 0.0) for m in MODELS}
            ref = results["kl_robust_kelly"]
            for m, result in results.items():
                shocks.append({"bps": bps, "basis": basis, "model": m,
                               "short": SHORT[m], **_outcome(result),
                               **risk_summary(result, ref)})

    parameter_error = {}
    sizer = WalkForwardSizer(cfg, contract)
    if len(snapshot) >= sizer.min_train:
        rng = np.random.default_rng(seed)
        models = ("kelly", "fractional_kelly", "kl_robust_kelly")
        repeats = int(cfg["experiment"].get("parameter_bootstrap_repetitions", 40))
        block = int(cfg["experiment"]["bootstrap_blocks"])
        rows = {m: [] for m in models}
        for _ in range(repeats):
            indices = est._draw_block_indices(len(snapshot), block, rng)
            sample = tuple(snapshot[i] for i in indices)
            h, _, _ = size_all(sizer, signals, sample)
            results = {m: simulate(m, h[m]) for m in models}
            ref = results["kl_robust_kelly"]
            for m, result in results.items():
                rows[m].append({"h": float(np.mean(list(h[m].values()))) if h[m] else 0.,
                                **_outcome(result), **risk_summary(result, ref)})
        for m, values in rows.items():
            h = np.array([r["h"] for r in values])
            growth = np.array([r["growth"] for r in values])
            mdd = np.array([r["mdd"] for r in values])
            finite = np.isfinite(growth).all()
            parameter_error[m] = {
                "n": repeats, "h_mean": float(h.mean()), "h_std": float(h.std(ddof=1)),
                "h_p05": float(np.quantile(h, .05)), "h_p95": float(np.quantile(h, .95)),
                "zero_frac": float(np.mean(h == 0)), "mdd_mean": float(mdd.mean()),
                "mdd_p95": float(np.quantile(mdd, .95)),
                "growth_mean": float(growth.mean()) if finite else None,
                "growth_std": float(growth.std(ddof=1)) if finite else None,
                "growth_p05": float(np.quantile(growth, .05)) if finite else None,
                "growth_p95": float(np.quantile(growth, .95)) if finite else None,
                "bankruptcy_rate": sum(r["bankrupt"] for r in values) / repeats,
                "match_rate": sum(r["match_status"] == "ok" for r in values) / repeats,
            }
    mp = cfg["model_params"]["ruin_cap"]
    return {
        "cost_stress": shocks,
        "parameter_error": parameter_error,
        "comparison_ok": all(match[m]["status"] == "ok" for m in ("kelly", "fractional_kelly")),
        "delta": {"delta_crit": curve.delta_crit, "h_kelly": curve.h_kelly,
                  "inner_width": curve.inner_width, "calibration_ref": curve.calibration_ref,
                  "robust_per_doc": curve.robust},
        "ruin": {**mp, "h_ruin": M.ruin_cap(mp["kappa"], mp["x_stress"]), "model_cap": cap},
    }
