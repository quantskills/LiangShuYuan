#!/usr/bin/env python3
"""
run.py —— kelly-position-sizing 参考实现主程序

    python run.py --config ../assets/config.research.yaml

流程（与 SKILL.md §3 一一对应）：
    Data Gate -> 冻结校验 -> 单位收益 -> 边际检验 -> 滚动估计 -> 五法求解 ->
    门控 -> 账户回放 -> 指标 -> 等风险匹配 -> 配对 bootstrap -> 稳健性 -> 产物
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from sizing import estimator as est
from sizing import models as M
from sizing.checks import data_gate, funding_flags, validate_config
from sizing.engine import run_sized, unit_net_returns
from sizing.markdown import write_markdown
from sizing.matching import assess_pair, calibrate, execution_risk, has_overlap, scaled_sizes
from sizing.sample_policy import snapshot_digest, stage_inputs, training_snapshot, windows
from sizing.report import (sha256, write_delta_curve, write_equity, write_io_index,
                           write_metrics, write_trades)
from sizing.risk import Contract, GateConfig
from sizing.robustness import run_robustness
from sizing.sizer import MODELS, SHORT, WalkForwardSizer, size_all

LOG: list[str] = []


def find_root(cfg_path: Path) -> Path | None:
    """向上查找含 assets/schema/config.schema.json 的目录。

    配置可能放在 assets/、assets/validation/、甚至项目外，不能假定固定层级。
    """
    for p in [cfg_path.parent, *cfg_path.parents]:
        if (p / "assets" / "schema" / "config.schema.json").exists():
            return p
    return None


def log(msg: str) -> None:
    line = f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] {msg}"
    print(line)
    LOG.append(line)


def require_inputs(cfg: dict, root: Path) -> list[str]:
    """缺文件必须干净报错，而不是崩在 read_csv。"""
    ddir = Path(root) / Path(cfg["strategy"]["frozen_signals_path"]).parent
    need = [root / cfg["strategy"]["frozen_signals_path"]]
    need.extend(ddir / f for f in ("bars.csv", "contract.json", "meta.json"))
    if cfg["strategy"].get("exit_rules_path"):
        need.append(root / cfg["strategy"]["exit_rules_path"])
    return [str(p) for p in need if not p.is_file()]


def load_inputs(cfg: dict):
    root = Path(cfg["_root"])
    sig_path = root / cfg["strategy"]["frozen_signals_path"]
    ddir = sig_path.parent

    bars_df = pd.read_csv(ddir / "bars.csv")
    bars_df["timestamp"] = pd.to_datetime(bars_df["timestamp"], utc=True, format="mixed")
    bars = {
        "timestamp": list(bars_df["timestamp"]),
        "open": bars_df["open"].to_numpy(float),
        "high": bars_df["high"].to_numpy(float),
        "low": bars_df["low"].to_numpy(float),
        "close": bars_df["close"].to_numpy(float),
        "mark": bars_df["mark"].to_numpy(float),
        "funding_time": funding_flags(bars_df["funding_time"]).to_numpy(),
        "funding_rate": bars_df["funding_rate"].to_numpy(float),
    }

    if "volume" in bars_df:
        bars["volume"] = pd.to_numeric(bars_df["volume"], errors="coerce").to_numpy()

    if cfg["costs"]["funding_sign"] == "short_pays_positive":
        bars["funding_rate"] = -bars["funding_rate"]

    sig_df = pd.read_csv(sig_path)
    sig_df["signal_time"] = pd.to_datetime(sig_df["generated_at_utc"], utc=True, format="mixed")
    sig_df["entry_time"] = pd.to_datetime(sig_df["planned_entry_at_utc"], utc=True, format="mixed")
    sig_df["exit_time"] = pd.to_datetime(sig_df["exit_at_utc"], utc=True, format="mixed")
    signals = sig_df.to_dict("records")

    cj = json.loads((ddir / "contract.json").read_text(encoding="utf-8"))
    required = {"symbol", "multiplier", "qty_step", "min_qty", "min_notional",
                "leverage_cap", "im_rate", "mmr"}
    if required - cj.keys():
        raise ValueError(f"contract.json 缺少 {sorted(required - cj.keys())}")
    contract = Contract(**cj)
    for key in required - {"symbol"}:
        if not np.isfinite(cj[key]) or cj[key] < 0:
            raise ValueError(f"合约规则 {key} 需要有限非负数")
    if (contract.multiplier <= 0 or contract.qty_step <= 0 or contract.leverage_cap <= 0
            or not 0 <= contract.mmr < contract.im_rate <= 1):
        raise ValueError("合约乘数、步长、杠杆和保证金率无效")
    if contract.symbol != cfg["market"]["symbol"]:
        raise ValueError("contract.json 标的与配置不一致")
    fee_per_leg = float(cfg["costs"]["fee_per_leg"])
    by_contract = cfg["costs"]["fee_basis"] == "contract"
    contract.fee_per_leg = 0.0 if by_contract else fee_per_leg
    contract.fee_per_contract = fee_per_leg if by_contract else 0.0
    contract.leverage_cap = min(contract.leverage_cap, float(cfg["account"]["max_notional_leverage"]))
    meta = json.loads((ddir / "meta.json").read_text(encoding="utf-8"))
    return bars, signals, contract, meta, bars_df, sig_df


def make_gate(cfg: dict) -> GateConfig:
    g, a = cfg["gate"], cfg["account"]
    ext = g["external_risk_budget"]
    return GateConfig(
        use_leverage_cap=g["use_exchange_leverage_cap"],
        use_initial_margin_cap=g["use_initial_margin_cap"],
        use_mark_price_stress=g["use_mark_price_stress"],
        use_min_notional=g["use_min_notional"],
        margin_buffer=min(float(a["margin_buffer_fraction"]), float(a["max_initial_margin_fraction"])),
        mark_stress_pct=float(a["mark_stress_pct"]),
        account_cap=float(a["account_notional_cap"]),
        allocation=g["allocation"],
        external_risk_budget_enabled=bool(ext["enabled"]),
        external_r=float(ext["per_trade_budget"] or 0.01),
        external_d=float(ext["stop_distance_default"] or 0.02),
        external_c=float(ext["cost_buffer_default"] or 0.001),
        external_g=float(ext["buffer_default"] or 0.0),
    )


def metrics_row(res, model, variant, split, signals, h_map, sigma):
    eq = pd.DataFrame(res.equity)
    ts = list(eq["timestamp_utc"])
    e = eq["equity"].to_numpy(float)
    alg = est.annual_log_growth(e, ts)
    daily = eq.set_index("timestamp_utc")["equity"].resample("1D").last().ffill()
    account_path = np.r_[e[0], daily.to_numpy(float)]
    r = np.diff(np.log(account_path)) if (account_path > 0).all() else np.array([])
    tr = pd.DataFrame(res.trades, columns=[
        "signal_id", "qty_filled", "entry_price", "fees", "funding_net", "gate_reason",
        "liquidated", "bankrupt", "h_executed", "exit_reason",
    ])
    hv = np.array([h_map.get(s, 0.0) for s in tr["signal_id"]], float)
    filled = tr["qty_filled"].to_numpy(float) > 0
    live = tr[filled]
    h_exec = live["h_executed"].to_numpy(float) if len(live) else np.array([])

    return {
        "model": model, "variant": variant, "split": split,
        "annual_log_growth": alg, "cagr": float(np.expm1(alg)),
        "mdd": est.max_drawdown(e),
        "drawdown_duration": est.drawdown_duration(e, ts),
        "tail_cvar": est.tail_cvar(r, 0.05) if r.size > 2 else np.nan,
        "liquidation_count": int(live["liquidated"].sum()) if len(live) else 0,
        "avg_effective_leverage": float(h_exec.mean()) if h_exec.size else 0.0,
        "avg_margin_utilization": float(eq["initial_margin"].mean() / max(eq["equity"].mean(), 1e-9)),
        "total_fees": float(live["fees"].sum()) if len(live) else 0.0,
        "total_funding": float(live["funding_net"].sum()) if len(live) else 0.0,
        "total_slippage": float("nan"),
        "turnover": res.meta["turnover"],
        "trade_execution_rate": float(filled.mean()) if filled.size else 0.0,
        "gate_binding_rate": float((tr.loc[tr["gate_reason"] != "zero", "gate_reason"].fillna("ok") != "ok").mean())
                             if len(tr.loc[tr["gate_reason"] != "zero"]) else 0.0,
        "zero_position_rate": float((tr["gate_reason"] == "zero").mean()) if len(tr) else 0.0,
        "mean_h": float(hv.mean()) if hv.size else 0.0,
        "mean_risk": execution_risk(res, signals, sigma),
        "n_trades": int(filled.sum()),
        "status": "bankrupt" if res.meta["bankruptcies"] else "ok",
    }


def select_hyperparams(cfg, val, snapshot, contract, replay):
    """Select sizing hyperparameters on an independent validation account."""
    if not cfg["experiment"].get("select_hyperparams", True) or not val:
        return cfg
    mp = cfg["model_params"]

    def pick(field, candidates, model):
        cands = [float(x) for x in (candidates or [])]
        if not cands:
            return None
        best = None
        for v in cands:
            c = copy.deepcopy(cfg)
            c["_root"] = cfg.get("_root")
            c["model_params"][field] = v
            s = WalkForwardSizer(c, contract)
            h_all, _, _ = size_all(s, val, snapshot)
            result = replay("selection", h_all[model])
            g = est.annual_log_growth([e["equity"] for e in result.equity],
                                      [e["timestamp_utc"] for e in result.equity])
            log(f"  select {field}={v:.6g}: validation_growth={g:+.4f}")
            if best is None or g > best[0] + 1e-12:
                best = (g, v)
        return best

    bg = pick("fraction_kelly_selected",
              mp.get("fraction_kelly_candidates") or [], "fractional_kelly")
    if bg is not None:
        mp["fraction_kelly_selected"] = bg[1]
        log(f"selected fraction_kelly_selected={bg[1]:.6g} "
            f"(validation growth {bg[0]:+.4f})")
    bd = pick("robust_kl_radius_selected",
              mp.get("robust_kl_radius_candidates") or [], "kl_robust_kelly")
    if bd is not None:
        mp["robust_kl_radius_selected"] = bd[1]
        log(f"selected robust_kl_radius_selected={bd[1]:.6g} "
            f"(validation growth {bd[0]:+.4f})")
    return cfg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--root", default=None)
    ap.add_argument("--skip-robustness", action="store_true")
    ap.add_argument("--freeze-baseline", action="store_true",
                    help="锁定独立的 FR/VOL 原始基线（之后每次运行自动比对）")
    a = ap.parse_args(argv)

    cfg_path = Path(a.config).resolve()
    root = Path(a.root).resolve() if a.root else find_root(cfg_path)
    if root is None:
        print("ERROR: 找不到项目根目录（需包含 assets/schema/config.schema.json）。"
              "请用 --root 指定。")
        return 2
    LOG.clear()
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["_root"] = str(root)

    outdir = root / cfg["outputs"]["directory"]
    outdir.mkdir(parents=True, exist_ok=True)
    log(f"config={cfg_path}")
    log(f"root={root}  out={outdir}")

    schema_path = root / "assets/schema/config.schema.json"
    if not schema_path.exists():
        log(f"CONFIG ERROR: schema 不存在 {schema_path}")
        return 2
    errs = validate_config(cfg, schema_path)
    if errs:
        for e in errs:
            log(f"CONFIG ERROR: {e}")
        (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
        return 2
    log("config schema: OK")

    missing = require_inputs(cfg, root)
    if missing:
        for m_ in missing:
            log(f"DATA ERROR: 缺少输入文件 {m_}")
            log("  本工具只接受真实数据，不会生成任何替代数据。")
        (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
        return 3

    try:
        bars, signals, contract, meta, bars_df, sig_df = load_inputs(cfg)
    except (OSError, TypeError, ValueError, KeyError) as error:
        log(f"DATA ERROR: {error}")
        (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
        return 3
    label = str(meta.get("label", "")).upper()
    if label in ("TEST_FIXTURE", "SYNTHETIC_DEMO") and not bool(
            cfg["research"].get("allow_test_fixture", False)):
        log(f"Data Gate FAIL: 数据标签 {label} 是测试夹具；real 模式默认拒绝"
            f"（research.allow_test_fixture=false）")
        (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
        return 3
    gate_status, gate_notes = data_gate(cfg, sig_df, bars_df, root)
    log(f"Data Gate: {gate_status}")
    for n in gate_notes:
        log(f"  - {n}")
    if gate_status == "FAIL":
        log("Data Gate FAIL：拒绝产出实证结论。")
        (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
        return 3

    ddir = Path(root / cfg["strategy"]["frozen_signals_path"]).parent
    inputs = [Path(root / cfg["strategy"]["frozen_signals_path"]),
              ddir / "bars.csv", ddir / "contract.json", ddir / "meta.json", cfg_path]

    log(f"signals={len(signals)} bars={len(bars['timestamp'])}")
    try:
        slip_bps = float(cfg["costs"]["slippage_bps"])
    except (KeyError, TypeError, ValueError):
        log("CONFIG ERROR: costs.slippage_bps 缺失/非法（应为 number）")
        (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
        return 2
    exp = cfg["experiment"]
    tw, vw, sw = windows(exp)
    gate_cfg = make_gate(cfg)
    embargo = pd.Timedelta(hours=exp.get("embargo_hours", 24))
    # Build labels from training decisions and training bars only.
    train_bars, train_signals = stage_inputs(bars, signals, tw)
    unit = unit_net_returns(train_bars, train_signals, contract, slip_bps)
    snapshot, excluded = training_snapshot(unit, signals, tw, embargo)
    snapshot_id = snapshot_digest(snapshot)
    log(f"training snapshot: n={len(snapshot)} sha256={snapshot_id}")
    if not snapshot:
        log("DATA ERROR: 没有符合窗口和 embargo 的已结算训练交易")
        (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
        return 3
    x_train = np.array([label.x for label in snapshot])
    if x_train.size >= 10:
        edge = est.edge_test(x_train, block=int(exp["bootstrap_blocks"]),
                             reps=int(exp["bootstrap_repetitions"]),
                             seed=int(cfg["research"]["seed"]))
        sigma_train = float(np.std(x_train, ddof=1)) if x_train.size > 1 else float("nan")
        try:
            mde_val = float(est.mde(sigma_train, int(x_train.size)))
            req_n = float(est.required_n(sigma_train, 0.01))
        except Exception:
            mde_val, req_n = float("nan"), float("nan")
    else:
        edge = {"mean": float("nan"), "p_value": float("nan"),
                "verdict": "data_insufficient"}
        sigma_train, mde_val, req_n = float("nan"), float("nan"), float("nan")
    log(f"edge test (train): mean={edge.get('mean', float('nan')):.5f} "
        f"t={edge.get('t_stat', float('nan')):.2f} "
        f"p={edge.get('p_value', float('nan')):.4f} -> {edge.get('verdict')}")
    log(f"power: n_train={x_train.size} sigma={sigma_train:.6f} "
        f"MDE={mde_val:.6f} required_n(1%/trade)={req_n:.1f}")

    vb, val = stage_inputs(bars, signals, vw)
    tb, test = stage_inputs(bars, signals, sw)
    sbars = {"validation": vb, "test": tb}
    ssigs = {"validation": val, "test": test}
    h_by_split, sigmas = {}, {}

    def replay(split, model, h, extra_cost=0.0, *, record_events=False):
        return run_sized(sbars[split], ssigs[split], h, contract, gate_cfg, model,
                         float(cfg["account"]["initial_equity"]), slip_bps + extra_cost,
                         cfg["account"]["margin_mode"], end_mark_only=True,
                         record_events=record_events)

    cfg = select_hyperparams(cfg, val, snapshot, contract,
                            lambda m, h: replay("validation", m, h))
    sizer = WalkForwardSizer(cfg, contract)
    caps = {m: sizer.cap if m != "fixed_risk" else float("inf") for m in MODELS}
    for split, cohort in ssigs.items():
        h_by_split[split], sigmas[split], _ = size_all(sizer, cohort, snapshot)

    em = cfg.get("comparison", {}).get("exposure_matching", {"enabled": False, "reference_model": "kl_robust_kelly"})
    reference_model = em["reference_model"]
    scales = dict.fromkeys(MODELS, 1.0)
    match = {m: {"scale": 1.0, "status": "disabled", "err_test": None} for m in MODELS}
    calibration = []
    raw = {}
    matched = {}
    for split in ssigs:
        raw[split] = {m: replay(split, f"{m}@raw", h_by_split[split][m], record_events=True)
                      for m in MODELS}
        if split == "validation" and em["enabled"]:
            reference = raw[split][reference_model]
            risk_ref = execution_risk(reference, val, sigmas[split])
            for m in MODELS:
                risk = execution_risk(raw[split][m], val, sigmas[split])
                if m == reference_model:
                    status, _ = assess_pair(reference, risk, reference, risk_ref)
                    match[m].update(status=status, risk_val=risk)
                elif m in em["matched_models"] and not reference.meta["bankruptcies"]:
                    chosen, attempts = calibrate(lambda h: replay(split, m, h),
                                                  h_by_split[split][m], val, sigmas[split], risk_ref, caps[m])
                    scales[m] = chosen["scale"]
                    match[m].update(scale=scales[m], status=chosen["status"],
                                    risk_val=chosen["risk"], err_val=chosen["error"])
                    calibration.extend({"model": m, **attempt} for attempt in attempts)
                match[m]["validation_status"] = match[m]["status"]

        matched[split] = {
            m: replay(split, f"{m}@matched", scaled_sizes(h_by_split[split][m], scales[m], caps[m]),
                      record_events=True)
            for m in MODELS
        }

    if em["enabled"]:
        reference = matched["test"][reference_model]
        risk_ref = execution_risk(reference, test, sigmas["test"])
        overlap = has_overlap(val) or has_overlap(test)
        for m, result in matched["test"].items():
            risk = execution_risk(result, test, sigmas["test"])
            status, error = assess_pair(result, risk, reference, risk_ref)
            if match[m]["status"] == "ok":
                match[m]["status"] = "overlap_unverified" if overlap and status == "ok" else status
            match[m].update(risk_test=risk, err_test=error,
                            test_execution_status=status,
                            test_gate_hits=result.meta["gate_binding"],
                            test_orders_blocked=result.meta["gate_blocked"])
            log(f"{SHORT[m]} execution risk status={match[m]['status']} error={error}")

    h_all = h_by_split["test"]
    h_matched = {m: scaled_sizes(h_all[m], scales[m], caps[m]) for m in MODELS}
    res_raw, res_m = raw["test"], matched["test"]
    hk_mean = float(np.mean(list(h_all["kelly"].values()))) if test else 0.0
    rows = []
    for split, cohort in ssigs.items():
        for m in MODELS:
            hm = h_by_split[split][m]
            for variant, result in (("raw", raw[split][m]), ("matched", matched[split][m])):
                h = hm if variant == "raw" else scaled_sizes(hm, scales[m], caps[m])
                row = metrics_row(result, f"{m}@{variant}", variant, split, cohort, h,
                                  sigmas[split])
                if variant == "matched":
                    row["match_status"] = match[m].get("validation_status", "disabled") if split == "validation" else match[m]["status"]
                    row["match_error"] = match[m].get("err_val" if split == "validation" else "err_test")
                rows.append(row)

    # 实际暴露口径的 Kelly 倍数：理论比值会在门控后失真，必须同时给执行比值
    k_exec = {(r["variant"], r["split"]): r.get("avg_effective_leverage", 0.0)
              for r in rows if r["model"].startswith("kelly@")}
    for r in rows:
        key = (r["variant"], r["split"])
        base = k_exec.get(key, 0.0)
        r["h_exec_ratio_vs_k"] = (r.get("avg_effective_leverage", 0.0) / base) if base else np.nan
    # 理论倍数也要用同一 variant 的 K 作分母，否则 matched 行会拿 raw K 比
    k_h = {(r["variant"], r["split"]): r.get("mean_h", 0.0)
           for r in rows if r["model"].startswith("kelly@")}
    for r in rows:
        base = k_h.get((r["variant"], r["split"]), 0.0)
        r["h_ratio_vs_k"] = (r.get("mean_h", 0.0) / base) if base else np.nan
    log(f"metrics rows: {len(rows)}")

    def eq_of(res):
        return [e["equity"] for e in res.equity], [e["timestamp_utc"] for e in res.equity]

    bs = {}
    ref_eq, ref_ts = eq_of(res_m["kl_robust_kelly"])
    for m in MODELS:
        if m == "kl_robust_kelly":
            continue
        e, t = eq_of(res_m[m])
        n = min(len(e), len(ref_eq))
        if n < 5:
            continue
        d = est.paired_growth_diff(ref_eq[-n:], e[-n:], ref_ts[-n:],
                                   block=int(exp["bootstrap_blocks"]),
                                   reps=int(exp["bootstrap_repetitions"]),
                                   alpha=1 - float(exp["confidence_level"]),
                                   seed=int(cfg["research"]["seed"]))
        bs[m] = d
        log(f"  DRK−{SHORT[m]:4s} diff={d['diff']:+.4f} "
            f"CI=[{d['lo']:+.4f},{d['hi']:+.4f}] n_days={d['n_days']}")

    for row in rows:
        base = row["model"].split("@")[0]
        if row["split"] == "test" and row["variant"] == "matched" and base in bs:
            row["bootstrap_ci_low"] = bs[base]["lo"]
            row["bootstrap_ci_high"] = bs[base]["hi"]

    for variant in ("raw", "matched"):
        subset = {r["model"].split("@")[0]: r for r in rows
                  if r["split"] == "test" and r["variant"] == variant}
        for r in subset.values():
            for key, base in (("delta_vs_fr", "fixed_risk"), ("delta_vs_vol", "vol_target")):
                growth, ref = r["annual_log_growth"], subset[base]["annual_log_growth"]
                r[key] = growth - ref if np.isfinite(growth) and np.isfinite(ref) else np.nan

    lock_path = outdir / "baseline_lock.json"
    eff_cfg = {k: v for k, v in cfg.items() if not str(k).startswith("_")}
    eff_text = yaml.safe_dump(eff_cfg, allow_unicode=True, sort_keys=False)
    if cfg["strategy"].get("exit_rules_path"):
        inputs.append(root / cfg["strategy"]["exit_rules_path"])
    data_hashes = {str(p.relative_to(root)) if p.is_relative_to(root) else str(p): sha256(p)
                   for p in inputs if p != cfg_path}
    code_root = Path(__file__).resolve().parent
    code = {str(p.relative_to(code_root)): sha256(p)
            for p in [Path(__file__).resolve(), *sorted((code_root / "sizing").glob("*.py"))]}
    mp = cfg["model_params"]
    base_cfg = {k: cfg[k] for k in ("market", "strategy", "account", "costs", "gate")}
    base_cfg["rules"] = {k: mp.get(k) for k in
                         ("volatility_target_annual", "min_train_trades", "ruin_cap", "kelly_model_cap")}
    lock = {
        "schema_version": 2, "model": ["fixed_risk@raw", "vol_target@raw"],
        "inputs": data_hashes, "code": code, "definition": base_cfg,
        "training_snapshot_id": snapshot_id, "embargo_hours": embargo.total_seconds() / 3600,
        "windows": [[x.isoformat() for x in window] for window in (tw, vw, sw)],
        "account_policy": "separate_flat_accounts_mark_at_end",
        "test": {m: {k: (r[k] if np.isfinite(r[k]) else None)
                     for k in ("annual_log_growth", "mdd", "mean_h", "n_trades")}
                 for r in rows if r["split"] == "test"
                 for m in (r["model"],) if m in ("fixed_risk@raw", "vol_target@raw")},
    }
    comparison_path = outdir / "comparison_lock.json"
    comparison = {
        "training_snapshot_id": snapshot_id, "reference_model": reference_model,
        "risk_measure": "common_signal_mean_executed_h_times_training_sigma",
        "matched_scales": scales, "delta": mp.get("robust_kl_radius_selected"),
        "gamma": mp.get("fraction_kelly_selected"), "code": code, "inputs": data_hashes,
        "effective_config_sha256": hashlib.sha256(eff_text.encode()).hexdigest(),
    }
    if comparison_path.exists() and json.loads(comparison_path.read_text(encoding="utf-8")) != comparison:
        log("COMPARISON ERROR: 对照配置已变化，请用新的输出目录保存新研究版本")
        (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
        return 2

    baseline = {"status": "new"}
    if lock_path.exists():
        old = json.loads(lock_path.read_text(encoding="utf-8"))
        if {k: v for k, v in old.items() if k != "frozen_at_utc"} != lock:
            log("BASELINE ERROR: 原始基线锁不一致，请使用新的输出目录保留新研究版本")
            (outdir / "run_FAILED.log").write_text("\n".join(LOG), encoding="utf-8")
            return 2
        baseline = {"status": "compared", "lock": old}
    elif a.freeze_baseline:
        lock["frozen_at_utc"] = datetime.now(timezone.utc).isoformat()
        with lock_path.open("x", encoding="utf-8") as stream:
            json.dump(lock, stream, indent=2, ensure_ascii=False)
        baseline = {"status": "frozen", "lock": lock}

    fx = x_train
    if mp.get("kelly_distribution") == "raw":
        fcenters, fp = fx, np.full(len(fx), 1.0 / len(fx))
    else:
        fcenters, fp, _, _ = M.make_bins(
            fx, int(mp["kl_binning"]["bins"]),
            smoothing=mp["kl_binning"].get("smoothing", "add_alpha"),
            alpha=float(mp["kl_binning"].get("alpha", 1.0)))
    if x_train.mean() <= 0:
        fcenters, fp = np.array([x_train.mean()]), np.array([1.])
    curve = M.delta_curve(fcenters, fp, sizer.cap, n_train=len(fx))
    log(f"delta_crit={curve.delta_crit:.6f} inner_width={curve.inner_width:.6f} "
        f"calib={curve.calibration_ref:.6f} robust={curve.robust}")
    write_delta_curve(curve, outdir / "delta_curve.csv", extra={
        "n_train": len(fx), "bins": len(fcenters),
        "delta_crit": curve.delta_crit, "h_kelly": curve.h_kelly,
        "inner_width": curve.inner_width, "calibration_ref": curve.calibration_ref,
        "robust_per_doc_criterion": curve.robust,
        "criterion": "inner_width >= 2*(k-1)/(2n)",
    })

    robust = run_robustness(cfg, contract, test, snapshot,
                            lambda m, h, cost: replay("test", m, h, cost),
                            curve, sizer.cap, seed=int(cfg["research"]["seed"]),
                            skip=a.skip_robustness, scales=scales, sigma=sigmas["test"],
                            base_h=h_all, match=match, caps=caps)

    fitted = sizer.fit(snapshot)
    params = {
        "training_snapshot_id": snapshot_id, "n": len(snapshot),
        "training_win_rate": float(np.mean(x_train > 0)),
        "model_params": mp,
        "fit": {k: v.tolist() if isinstance(v, np.ndarray) else v for k, v in (fitted or {}).items()
                if k != "x"},
    }
    params_id = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
    results = [(split, res) for by_split in (raw, matched)
               for split, models in by_split.items() for res in models.values()]
    write_trades([{**t, "split": split, "params_snapshot_id": params_id}
                  for split, res in results for t in res.trades], outdir / "trades.csv")
    write_equity([{**e, "split": split} for split, res in results for e in res.equity],
                 outdir / "equity_curve.csv")
    events = [{**e, "split": split, "params_snapshot_id": params_id}
              for split, res in results for e in res.events]
    pd.DataFrame(events, columns=["split", "model", "timestamp_utc", "event", "signal_id",
                                  "wallet_delta", "wallet_balance", "price", "qty",
                                  "params_snapshot_id"]).to_csv(outdir / "events.csv", index=False)
    ledger = []
    for split, result in results:
        last = result.equity[-1]
        init = result.equity[0]["account_balance"]
        wallet = init + sum(e["wallet_delta"] for e in result.events)
        error = last["equity"] - (wallet + last["unrealized_pnl"])
        ledger.append({"split": split, "model": result.model, "initial_balance": init,
                       "wallet_from_events": wallet, "wallet_reported": last["account_balance"],
                       "unrealized_pnl": last["unrealized_pnl"], "equity_reported": last["equity"],
                       "equity_error": error, "reconciled": bool(np.isclose(error, 0., atol=1e-7))})
    (outdir / "ledger_reconciliation.json").write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    pd.DataFrame(calibration, columns=["model", "scale", "risk", "error", "status",
                                       "gate_hits", "orders_blocked"]).to_csv(outdir / "matching_calibration.csv", index=False)
    pd.DataFrame([{"model": m, **record} for m, record in match.items()]).to_csv(
        outdir / "matching_audit.csv", index=False)
    (outdir / "training_manifest.json").write_text(json.dumps({
        "sha256": snapshot_id, "window": [x.isoformat() for x in tw],
        "embargo_hours": embargo.total_seconds() / 3600, "labels": [asdict(t) for t in snapshot],
        "excluded": excluded, "evaluation_signal_ids": {
            split: [s["signal_id"] for s in cohort] for split, cohort in ssigs.items()
        },
    }, default=str, indent=2, ensure_ascii=False), encoding="utf-8")
    (outdir / "params_snapshot.json").write_text(json.dumps({
        "sha256": params_id, **params,
    }, indent=2), encoding="utf-8")
    comparison_path.write_text(json.dumps(comparison, indent=2), encoding="utf-8")
    pd.DataFrame(robust.get("cost_stress", []), columns=[
        "basis", "bps", "model", "growth", "mdd", "liq", "bankrupt",
        "risk", "match_error", "match_status",
    ]).to_csv(outdir / "cost_stress.csv", index=False)
    write_metrics(rows, outdir / "metrics.csv")
    (outdir / "config.yaml").write_text(eff_text, encoding="utf-8")

    ctx = dict(cfg=cfg, gate_status=gate_status, gate_notes=gate_notes, meta=meta,
               edge=edge, rows=rows, bs=bs, curve=curve, robust=robust,
               h_all=h_all, h_matched=h_matched, scales=scales, signals=signals,
               match=match, mde=mde_val, req_n=req_n, sigma_train=sigma_train,
               edge_n=int(x_train.size),
               sw=sw, vw=vw, tw=tw, hk_mean=hk_mean, sizer=sizer,
               res_raw=res_raw, res_m=res_m, sigma=sigmas["test"], baseline=baseline)
    write_markdown(ctx, outdir)

    cfg["research"]["data_label"] = meta.get("label", "UNKNOWN")
    (outdir / "run_FAILED.log").unlink(missing_ok=True)
    (outdir / "run.log").write_text("\n".join(LOG), encoding="utf-8")
    names = ["research_protocol.md", "data_audit.md", "model_spec.md", "config.yaml",
             "trades.csv", "equity_curve.csv", "metrics.csv", "delta_curve.csv",
             "robustness_report.md", "conclusion.md", "baseline_lock.json",
             "delta_curve.meta.json", "run.log", "training_manifest.json", "params_snapshot.json",
             "events.csv", "ledger_reconciliation.json", "matching_calibration.csv",
             "matching_audit.csv", "comparison_lock.json", "cost_stress.csv"]
    write_io_index(outdir, [p for p in inputs if Path(p).exists()],
                   [outdir / n for n in names if (outdir / n).exists()],
                   " ".join([sys.executable] + sys.argv), cfg)
    log(f"done -> {outdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
