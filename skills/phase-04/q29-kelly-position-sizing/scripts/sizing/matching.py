"""Calibrate a sizing multiplier against the execution engine on validation data."""
from __future__ import annotations

import math

import numpy as np


TOLERANCE = 0.05
MAX_SCALE = 20.0


def execution_risk(result, signals, sigma):
    if not signals:
        return math.nan
    executed = {t["signal_id"]: t["h_executed"] for t in result.trades}
    # Zero-size and rejected orders remain in the common denominator.
    return math.fsum(abs(executed.get(s["signal_id"], 0.0)) * sigma[s["signal_id"]]
                     for s in signals) / len(signals)


def has_overlap(signals):
    last_exit = None
    for signal in sorted(signals, key=lambda s: s["entry_time"]):
        if signal["direction"] == 0:
            continue
        if last_exit is not None and signal["entry_time"] <= last_exit:
            return True
        last_exit = signal["exit_time"]
    return False


def assess(risk, reference):
    if not math.isfinite(risk) or not math.isfinite(reference):
        return "unmatchable", None
    if reference <= 0:
        return ("both_zero" if risk <= 0 else "zero_reference"), None
    error = abs(risk - reference) / reference
    return ("ok" if error <= TOLERANCE else "mismatch"), error


def assess_pair(result, risk, reference_result, reference):
    if result.meta["bankruptcies"] or reference_result.meta["bankruptcies"]:
        return "bankrupt", None
    return assess(risk, reference)


def scaled_sizes(h, scale, cap=math.inf):
    return {sid: min(value * scale, cap) for sid, value in h.items()}


def calibrate(replay, h, signals, sigma, reference_risk, cap=math.inf):
    candidates = {}

    def evaluate(scale):
        if scale not in candidates:
            res = replay(scaled_sizes(h, scale, cap))
            risk = execution_risk(res, signals, sigma)
            status, error = assess(risk, reference_risk)
            if res.meta["bankruptcies"]:
                status, error = "bankrupt", None
            candidates[scale] = {"scale": scale, "risk": risk, "error": error,
                                 "status": status, "gate_hits": res.meta["gate_binding"],
                                 "orders_blocked": res.meta["gate_blocked"]}
        return candidates[scale]

    base = evaluate(1.0)
    if not math.isfinite(reference_risk) or reference_risk <= 0:
        return base, list(candidates.values())
    if base["status"] == "ok":
        return base, list(candidates.values())
    if base["risk"] > 0:
        evaluate(min(MAX_SCALE, reference_risk / base["risk"]))
    for scale in np.geomspace(0.0125, MAX_SCALE, 17):
        evaluate(float(scale))

    def rank(row):
        return (row["error"] if row["error"] is not None else math.inf,
                abs(row["scale"] - 1.0), row["scale"])

    for _ in range(2):
        best = min(candidates.values(), key=rank)["scale"]
        grid = sorted(candidates)
        idx = grid.index(best)
        for scale in np.linspace(grid[max(0, idx - 1)], grid[min(len(grid) - 1, idx + 1)], 9):
            evaluate(float(scale))
    chosen = min(candidates.values(), key=rank).copy()
    if chosen["scale"] == MAX_SCALE:
        chosen["status"] = "clipped"
    elif chosen["status"] != "ok":
        chosen["status"] = "unmatchable"
    return chosen, list(candidates.values())
