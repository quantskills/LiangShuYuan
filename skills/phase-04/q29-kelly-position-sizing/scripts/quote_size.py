#!/usr/bin/env python3
"""Quote a conditional position from a real, frozen training return distribution."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from run import find_root, load_inputs, make_gate, require_inputs
from sizing.checks import data_gate, validate_config
from sizing.engine import fill_price, unit_net_returns
from sizing.models import kelly_h, model_cap
from sizing.report import sha256
from sizing.risk import size_order
from sizing.sample_policy import snapshot_digest, stage_inputs, training_snapshot, windows


def quote_case(x, p, equity, price, loss_budget, stress, fraction, cap, contract, gate):
    wins = x > 0
    n_win = int(wins.sum())
    n_nonwin = len(x) - n_win
    if not n_win or not n_nonwin or min(x) >= 0:
        raise ValueError("训练期需同时有真实盈利和亏损样本")
    weights = np.where(wins, p / n_win, (1 - p) / n_nonwin)
    mean = float(np.dot(x, weights))
    # The theoretical solve uses the empirical insolvency bound only. Apply
    # fractional Kelly, then the risk budget and account limits separately.
    theoretical = kelly_h(x, weights, math.inf)
    budget_cap = loss_budget / (equity * stress)
    h_fractional = theoretical.h * fraction
    limits = {"fractional_kelly": h_fractional, "stress_loss_budget": budget_cap, "model_cap": cap}
    limiting_input = min(limits, key=limits.get)
    h_budgeted = limits[limiting_input]
    order = size_order(h_budgeted, 1.0, equity, price, contract, gate, free_cash=equity)
    notional = contract.notional(order.qty, price)
    return {
        "win_rate": p, "expected_net_return_per_unit": mean,
        "kelly_notional_to_equity_theoretical": theoretical.h,
        "kelly_solver_status": theoretical.status,
        "fractional_kelly_before_caps": h_fractional,
        "loss_budget_exposure_cap": budget_cap, "model_exposure_cap": cap,
        "quantity": order.qty, "notional": notional, "initial_margin": order.margin,
        "opening_commission": contract.commission(order.qty, price),
        "stress_loss_amount": notional * stress,
        "expected_pnl_per_trade_conditional": notional * mean,
        "pre_execution_limit": limiting_input,
        "quantity_gate": order.reason, "account_binding": order.binding,
    }


def finite(value, name, *, minimum, maximum=math.inf):
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} 超出有效范围")
    return value


def calculate(args, cfg, root):
    equity = finite(args.equity, "equity", minimum=1e-9)
    loss_budget = finite(args.loss_budget, "loss-budget", minimum=0, maximum=equity)
    fraction = finite(args.fraction, "fraction", minimum=1e-12, maximum=1)
    claimed = [finite(p, "win-rate", minimum=1e-12, maximum=1 - 1e-12)
               for p in args.win_rate]
    adverse = finite(args.adverse_return, "adverse-return", minimum=0)
    bars, signals, contract, meta, bars_df, sig_df = load_inputs(cfg)
    if str(meta.get("label", "")).upper() in {"TEST_FIXTURE", "SYNTHETIC_DEMO"}:
        raise ValueError("快速仓位估算只接受真实行情")
    gate_status, notes = data_gate(cfg, sig_df, bars_df, root)
    if gate_status == "FAIL":
        raise ValueError("数据门禁失败：" + "；".join(notes))
    train_window, _, _ = windows(cfg["experiment"])
    train_bars, train_signals = stage_inputs(bars, signals, train_window)
    embargo = pd.Timedelta(hours=cfg["experiment"].get("embargo_hours", 24))
    slippage = cfg["costs"]["slippage_bps"]
    labels = unit_net_returns(train_bars, train_signals, contract, slippage)
    snapshot, _ = training_snapshot(labels, train_signals, train_window, embargo)
    x = np.array([t.x for t in snapshot])
    minimum = cfg["model_params"].get("min_train_trades", 30)
    if len(x) < max(2, minimum):
        raise ValueError(f"有效训练样本 {len(x)}，低于配置最少 {minimum}")
    if not (x > 0).any() or not (x < 0).any():
        raise ValueError("训练期需同时有真实盈利和亏损样本")

    price_info = {"kind": "user_supplied_assumed_fill"}
    price = args.price
    if args.entry_signal_id is not None:
        signal = next((s for s in signals if str(s["signal_id"]) == args.entry_signal_id), None)
        if signal is None or signal["direction"] == 0:
            raise ValueError("找不到有效历史入场信号")
        if signal["signal_time"] < train_window[1]:
            raise ValueError("历史参考信号必须出现在训练截止后")
        idx = bars["timestamp"].index(signal["entry_time"])
        if "volume" in bars and bars["volume"][idx] <= 0:
            raise ValueError("历史参考入场 bar 成交量为零")
        open_price = float(bars["open"][idx])
        price = fill_price(open_price, signal["direction"], slippage * 1e-4)
        price_info = {"kind": "historical_bar_open_with_assumed_slippage",
                      "signal_id": args.entry_signal_id, "bar_open": open_price,
                      "entry_time_utc": signal["entry_time"].isoformat()}
    price = finite(price, "price", minimum=1e-9)

    p_empirical = float(np.mean(x > 0))
    win = float(x[x > 0].mean())
    nonwin_loss = float(-x[x <= 0].mean())
    sample_worst = float(-x.min())
    stress = max(sample_worst, adverse)
    mp = cfg["model_params"]
    cap = model_cap(contract.leverage_cap, mp["ruin_cap"]["kappa"], mp["ruin_cap"]["x_stress"])
    if mp.get("kelly_model_cap") is not None:
        cap = min(cap, mp["kelly_model_cap"])
    gate = make_gate(cfg)

    def quote(p):
        return quote_case(x, p, equity, price, loss_budget, stress, fraction, cap, contract, gate)

    sig_path = root / cfg["strategy"]["frozen_signals_path"]
    paths = [args.config, sig_path, *(sig_path.parent / name for name in ("bars.csv", "contract.json", "meta.json"))]
    if cfg["strategy"].get("exit_rules_path"):
        paths.append(root / cfg["strategy"]["exit_rules_path"])
    one_step_notional = contract.notional(contract.qty_step, price)
    return {
        "scope": "conditional_sizing_scenario_for_flat_account",
        "market": cfg["market"]["symbol"],
        "market_data_source": cfg["market"]["price_source"],
        "gate_status": gate_status, "gate_notes": notes,
        "win_rate_definition": "probability a completed trade is profitable after modeled costs",
        "claimed_win_rate_verified": False,
        "training_window_utc": [t.isoformat() for t in train_window],
        "training_n": len(x), "training_snapshot_id": snapshot_digest(snapshot),
        "training_net_win_rate": p_empirical, "training_mean_net_return": float(x.mean()),
        "average_net_win": win, "average_net_nonwin_loss": nonwin_loss,
        "break_even_win_rate": nonwin_loss / (win + nonwin_loss),
        "sample_worst_net_loss_fraction": sample_worst,
        "loss_stress_fraction": stress, "additional_loss_floor": adverse,
        "equity": equity, "currency": cfg["account"]["currency"],
        "loss_budget": loss_budget, "fractional_kelly_fraction": fraction,
        "initial_margin_rate": contract.im_rate,
        "assumed_fill_price": price, "reference_price": price_info,
        "one_step_notional": one_step_notional,
        "one_step_initial_margin": one_step_notional * contract.im_rate,
        "one_step_stress_loss": one_step_notional * stress,
        "costs": cfg["costs"], "fee_source": cfg["market"]["fee_schedule_source"],
        "margin_source": cfg["market"]["margin_tiers_source"],
        "conditional_quotes": [quote(p) for p in claimed],
        "empirical_training_quote": quote(p_empirical),
        "input_sha256": {str(path): sha256(path) for path in paths},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--root", type=Path, help="项目根目录，配置在技能外时使用")
    parser.add_argument("--equity", type=float, required=True)
    parser.add_argument("--win-rate", type=float, action="append", required=True,
                        help="假设净胜率，小数，例如 0.60。可重复指定")
    parser.add_argument("--loss-budget", type=float, required=True, help="单笔压力亏损预算，账户币种")
    parser.add_argument("--fraction", type=float, default=.25, help="Kelly 后的缩仓倍数，默认 1/4")
    parser.add_argument("--adverse-return", type=float, default=0.,
                        help="追加净亏损压力比例，例如 0.02。不会弱于训练期最差交易")
    quote = parser.add_mutually_exclusive_group(required=True)
    quote.add_argument("--price", type=float, help="自行输入的参考成交价")
    quote.add_argument("--entry-signal-id", help="训练期结束后的历史信号，用其开盘参考价")
    parser.add_argument("--out", type=Path, help="另存 JSON")
    args = parser.parse_args()
    args.config = args.config.resolve()
    root = args.root.resolve() if args.root else find_root(args.config)
    if root is None:
        parser.error("找不到技能目录，请指定 --root")
    try:
        cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
        cfg["_root"] = str(root)
        errors = validate_config(cfg, root / "assets/schema/config.schema.json")
        if errors:
            raise ValueError("；".join(errors))
        if cfg["research"].get("allow_test_fixture"):
            raise ValueError("快速仓位估算不接受测试配置")
        missing = require_inputs(cfg, root)
        if missing:
            raise FileNotFoundError(f"缺少真实输入：{missing}")
        result = json.dumps(calculate(args, cfg, root), ensure_ascii=False, indent=2, allow_nan=False)
        if args.out is not None:
            args.out.write_text(result + "\n", encoding="utf-8")
        print(result)
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        print(f"无法估算：{error}", file=sys.stderr)
        return 3 if isinstance(error, FileNotFoundError) else 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
