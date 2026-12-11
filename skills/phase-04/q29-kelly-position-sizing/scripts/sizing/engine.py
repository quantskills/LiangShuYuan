"""
sizing.engine —— 事件驱动账户回放

两遍结构（对应 SKILL.md Step 2）：
  pass A ``unit_net_returns``：与 h 无关的单位名义净收益 x_i，供训练期估计。
  pass B ``run_sized``：在真实杠杆/费用/资金费/保证金/强平/取整下回放账户。

强平：cross 按账户权益判定，可亏穿保证金并把权益落到 0（记录 liquidation_shortfall）；
isolated 按逐仓公式、亏损以保证金为限。bar 内 mark 不可复原时标记 liquidation_unverified。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np

from .risk import Contract, GateConfig, GateResult, allocate_concurrent, size_order


def fill_price(reference, direction, slip):
    return reference * (1 + direction * slip)


def fee(contract, qty, price):
    return contract.commission(qty, price)


def funding_payment(contract, qty, direction, mark, rate):
    return direction * rate * contract.notional(qty, mark)


def gross_pnl(contract, qty, direction, price_in, price_out):
    return direction * qty * (price_out - price_in) * contract.multiplier


# --------------------------------------------------------------------------- #
# Pass A：单位名义净收益（与仓位无关）
# --------------------------------------------------------------------------- #
def unit_net_returns(bars: dict, signals: Sequence[dict], contract: Contract,
                     slippage_bps: float = 2.0) -> list[dict]:
    """x_i = s*(P_exit/P_entry - 1) - c_fee - c_funding。

    成交价已含滑点。双边费用以实际入场名义额归一化。
    """
    ts = bars["timestamp"]
    idx = {t: i for i, t in enumerate(ts)}
    o, c, mark = bars["open"], bars["close"], bars["mark"]
    fnd_t = bars["funding_time"]          # bool array
    fnd_r = bars["funding_rate"]
    slip = slippage_bps * 1e-4

    volume = bars.get("volume")
    out = []
    for s in signals:
        i_in, i_out = idx.get(s["entry_time"]), idx.get(s["exit_time"])
        if i_in is None or i_out is None or i_out <= i_in:
            continue
        if volume is not None and (volume[i_in] <= 0 or volume[i_out] <= 0):
            continue
        d = float(s["direction"])
        if d == 0:
            continue
        p_in = fill_price(o[i_in], d, slip)
        p_out = fill_price(c[i_out], -d, slip)
        notional = contract.notional(1, p_in)
        gross = gross_pnl(contract, 1, d, p_in, p_out) / notional
        c_fee = (fee(contract, 1, p_in) + fee(contract, 1, p_out)) / notional
        # The bar replay settles after entry and before the scheduled exit.
        c_fnd = sum(funding_payment(contract, 1, d, mark[j], fnd_r[j])
                    for j in range(i_in, i_out + 1) if fnd_t[j]) / notional
        x = gross - c_fee - c_fnd
        out.append({
            "signal_id": s["signal_id"], "direction": d, "x": float(x),
            "entry_index": i_in, "exit_index": i_out,
            "label_available_at": ts[i_out + 1] if i_out + 1 < len(ts) else None,
            "entry_price": float(p_in), "exit_price": float(p_out),
            "c_fee": float(c_fee), "c_slip": 0.0, "c_funding": float(c_fnd),
            "signal_time": s["signal_time"],
            "entry_time": s["entry_time"], "exit_time": s["exit_time"],
        })
    return out


# --------------------------------------------------------------------------- #
# Pass B：账户回放
# --------------------------------------------------------------------------- #
@dataclass
class Lot:
    signal_id: str
    direction: float
    qty: float
    entry_price: float
    entry_index: int
    margin: float
    im_rate: float
    mmr: float
    fee_in: float
    funding: float = 0.0
    liq_price: float = 0.0
    gate: Optional[GateResult] = None
    equity_before: float = 0.0
    peak_before: float = 0.0


@dataclass
class BacktestResult:
    model: str
    trades: List[dict] = field(default_factory=list)
    equity: List[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    events: List[dict] = field(default_factory=list)


def liquidation_price(entry: float, direction: float, im_rate: float,
                      mmr: float) -> float:
    """逐仓强平价。lambda = 1/im_rate。"""
    if direction > 0:
        return entry * (1.0 - im_rate) / (1.0 - mmr)
    return entry * (1.0 + im_rate) / (1.0 + mmr)


def run_sized(bars: dict, signals: Sequence[dict], h_map: Dict[str, float],
              contract: Contract, gate_cfg: GateConfig, model: str,
              initial_equity: float, slippage_bps: float = 2.0,
              margin_mode: str = "cross", *, end_mark_only: bool = False,
              record_events: bool = True) -> BacktestResult:
    ts = bars["timestamp"]
    n = len(ts)
    o, h_, l, c = bars["open"], bars["high"], bars["low"], bars["close"]
    mark = bars["mark"]
    fnd_t, fnd_r = bars["funding_time"], bars["funding_rate"]
    slip = slippage_bps * 1e-4
    volume = bars.get("volume")

    pos_of = {}
    for s in signals:
        pos_of.setdefault(s["entry_time"], []).append(s)
        pos_of.setdefault(("exit", s["exit_time"]), []).append(s)

    cash = float(initial_equity)
    lots: Dict[str, Lot] = {}
    res = BacktestResult(model=model)
    peak = initial_equity
    gate_binds, gate_blocked, total_signals = 0, 0, 0
    liq_count = 0
    bankruptcies = 0
    turnover = 0.0

    def equity_now(price: float) -> float:
        eq = cash
        for lot in lots.values():
            eq += lot.margin + lot.qty * (price - lot.entry_price) * lot.direction * contract.multiplier
        return eq

    def event(i, kind, sid="", amount=0.0, price=None, qty=None):
        if record_events:
            wallet = cash + sum(lot.margin for lot in lots.values())
            res.events.append({"model": model, "timestamp_utc": ts[i],
                               "event": kind, "signal_id": sid, "wallet_delta": amount,
                               "wallet_balance": wallet, "price": price, "qty": qty})

    def close_lot(i: int, lot: Lot, price: float, reason: str) -> None:
        nonlocal cash, liq_count, turnover
        d = lot.direction
        raw_pnl = gross_pnl(contract, lot.qty, d, lot.entry_price, price)
        pnl = raw_pnl
        liquidated = reason == "liquidated"
        settled = reason != "open_at_end"
        fee_out = fee(contract, lot.qty, price) if settled else 0.0
        adjustment = 0.0
        if liquidated:
            liq_count += 1
            if margin_mode == "isolated":
                # This approximation limits exit loss including the exit fee.
                adjustment = max(0.0, fee_out - pnl - lot.margin)
        pnl += adjustment
        if settled:
            cash += lot.margin + pnl - fee_out
            turnover += contract.notional(lot.qty, price)
            del lots[lot.signal_id]
            event(i, reason, lot.signal_id, pnl - fee_out, price, lot.qty)
        tr = {
            "model": model, "signal_id": lot.signal_id,
            "signal_time": lots_meta[lot.signal_id]["signal_time"],
            "side": "long" if d > 0 else "short",
            "equity_before": lot.equity_before,
            "h_theoretical": lot.gate.h_theoretical,
            "h_after_shrink": lot.gate.h_after_shrink,
            "h_after_gate": lot.gate.h_after_gate,
            "h_executed": lot.gate.h_executed,
            "qty_requested": lot.gate.qty_raw,
            "qty_filled": lot.qty,
            "entry_time": ts[lot.entry_index], "entry_price": lot.entry_price,
            "exit_time": ts[i] if settled else "", "exit_price": price if settled else np.nan,
            "exit_reason": reason, "settlement_adjustment": adjustment,
            "gross_pnl": raw_pnl,
            "fees": lot.fee_in + fee_out,
            "slippage_cost": float("nan"),  # 已含在成交价中，单列会重复计数
            "funding_net": lot.funding,
            "net_pnl": pnl - lot.fee_in - fee_out - lot.funding,
            "liquidated": liquidated,
            "bankrupt": False,
            "liquidation_shortfall": 0.0,
            "skip_reason": "", "gate_reason": lot.gate.binding or lot.gate.reason,
            "margin_initial": lot.margin,
            "margin_maintenance": contract.notional(lot.qty, price) * contract.mmr,
            "params_snapshot_id": "",
        }
        res.trades.append(tr)

    lots_meta = {s["signal_id"]: s for s in signals}

    if n:
        res.equity.append({
            "model": model, "timestamp_utc": ts[0], "equity": initial_equity,
            "account_balance": initial_equity, "unrealized_pnl": 0.0,
            "available_margin": initial_equity, "initial_margin": 0.0,
            "maintenance_margin": 0.0, "mark_price": o[0], "position_qty": 0.0,
            "peak_equity": initial_equity, "drawdown": 0.0, "liquidation_flag": 0,
            "event_type": "initial",
        })
    for i in range(n):
        # ---- 1) 开盘：入场 ----
        todays = [s for s in pos_of.get(ts[i], []) if not isinstance(s, tuple)]
        if todays:
            # There is no open mark in the legacy format. The preceding close is available.
            open_mark = mark[i - 1] if i else o[i]
            eq = equity_now(open_mark)
            existing = sum(contract.notional(l.qty, open_mark) for l in lots.values())
            hs = [h_map.get(s["signal_id"], 0.0) for s in todays]
            batch_equity = eq
            hs = allocate_concurrent(hs, eq, [o[i]] * len(todays),
                                     [contract.multiplier] * len(todays),
                                     existing, gate_cfg)
            for s, hh in zip(todays, hs):
                total_signals += 1
                d = float(s["direction"])
                px = fill_price(o[i], d, slip)
                h_model = float(h_map.get(s["signal_id"], 0.0))
                eq = equity_now(open_mark)
                requested = hh * batch_equity / eq if eq > 0 else 0.0
                g = size_order(requested if d and not bankruptcies else 0.0, 1.0, eq, px,
                               contract, gate_cfg, existing,
                               reserved_margin=sum(lot.margin for lot in lots.values()),
                               free_cash=cash)
                # 三值口径：h_theoretical 必须是模型原始值；hh 是聚合分配后的值。
                g.h_theoretical = h_model
                g.h_after_shrink = h_model   # 引擎层 gamma=1；聚合前原值
                if hh < h_model - 1e-12:
                    g.binding = "aggregate_cap"
                    g.reason = "aggregate_cap"
                if volume is not None and volume[i] <= 0 and d:
                    g.qty = 0.0
                    g.reason = g.binding = "no_liquidity"
                if g.qty <= 0:
                    gate_blocked += 1
                    res.trades.append({
                        "model": model, "signal_id": s["signal_id"],
                        "signal_time": s["signal_time"],
                        "side": "long" if d > 0 else "short", "equity_before": eq,
                        "h_theoretical": g.h_theoretical, "h_after_shrink": g.h_after_shrink,
                        "h_after_gate": g.h_after_gate,
                        "h_executed": 0.0, "qty_requested": g.qty_raw, "qty_filled": 0.0,
                        "entry_time": ts[i], "entry_price": px, "exit_time": "",
                        "exit_price": float("nan"), "gross_pnl": 0.0, "fees": 0.0,
                        "slippage_cost": float("nan"), "funding_net": 0.0, "net_pnl": 0.0,
                        "liquidated": False, "bankrupt": False, "liquidation_shortfall": 0.0,
                        "skip_reason": g.reason,
                        "gate_reason": g.binding or g.reason, "margin_initial": 0.0,
                        "margin_maintenance": 0.0, "params_snapshot_id": "",
                    })
                    continue
                if g.binding:
                    gate_binds += 1
                notional = contract.notional(g.qty, px)
                fee_in = fee(contract, g.qty, px)
                cash -= (g.margin + fee_in)
                turnover += notional
                lots[s["signal_id"]] = Lot(
                    signal_id=s["signal_id"], direction=d, qty=g.qty,
                    entry_price=px, entry_index=i, margin=g.margin,
                    im_rate=contract.im_rate, mmr=contract.mmr, fee_in=fee_in,
                    liq_price=liquidation_price(px, d, contract.im_rate, contract.mmr),
                    gate=g, equity_before=eq, peak_before=peak,
                )
                existing += contract.notional(g.qty, open_mark)
                event(i, "entry", s["signal_id"], -fee_in, px, g.qty)

        # ---- 2) 盘中：强平检查 ----
        if margin_mode == "isolated":
            # 逐仓：单仓保证金独立承担，强平价与 h 无关（λ=1/im_rate）
            for sid in list(lots.keys()):
                lot = lots[sid]
                d = lot.direction
                if d > 0 and l[i] <= lot.liq_price:
                    close_lot(i, lot, min(lot.liq_price, o[i]), "liquidated")
                elif d < 0 and h_[i] >= lot.liq_price:
                    close_lot(i, lot, max(lot.liq_price, o[i]), "liquidated")

        # ---- 3) 资金费 ----
        if fnd_t[i] and lots:
            for sid in list(lots.keys()):
                lot = lots[sid]
                amt = funding_payment(contract, lot.qty, lot.direction, mark[i], fnd_r[i])
                cash -= amt
                lot.funding += amt
                event(i, "funding", sid, -amt, mark[i], lot.qty)

        # Check maintenance before scheduled closes at the same close snapshot.
        if margin_mode == "cross" and lots:
            maint = sum(contract.notional(lot.qty, mark[i]) * lot.mmr for lot in lots.values())
            if equity_now(mark[i]) <= maint:
                for sid in sorted(lots, key=str):
                    lot = lots[sid]
                    close_lot(i, lot, fill_price(c[i], -lot.direction, slip), "liquidated")

        for signal in pos_of.get(("exit", ts[i]), []):
            lot = lots.get(signal["signal_id"])
            if lot is not None:
                close_lot(i, lot, fill_price(c[i], -lot.direction, slip), "signal_exit")

        if i == n - 1:
            for sid in list(lots):
                lot = lots[sid]
                price = mark[i] if end_mark_only else fill_price(c[i], -lot.direction, slip)
                close_lot(i, lot, price, "open_at_end" if end_mark_only else "end_of_sample")

        if not lots and cash <= 0 and not bankruptcies:
            bankruptcies += 1
            shortfall = max(-cash, 0.0)
            # Economic PnL stays in the trade rows. The account display floors at zero.
            cash = 0.0
            event(i, "equity_floor", amount=shortfall)
            if res.trades:
                res.trades[-1]["bankrupt"] = True
                res.trades[-1]["liquidation_shortfall"] = shortfall
        eq = equity_now(mark[i])
        peak = max(peak, eq)
        res.equity.append({
            "model": model, "timestamp_utc": ts[i], "equity": eq,
            "account_balance": cash + sum(lot.margin for lot in lots.values()),
            "unrealized_pnl": sum(
                lot.qty * (mark[i] - lot.entry_price) * lot.direction * contract.multiplier
                for lot in lots.values()),
            "available_margin": max(cash, 0.0),
            "initial_margin": sum(lot.margin for lot in lots.values()),
            "maintenance_margin": sum(
                contract.notional(lot.qty, mark[i]) * lot.mmr for lot in lots.values()),
            "mark_price": mark[i],
            "position_qty": sum(lot.qty * lot.direction for lot in lots.values()),
            "peak_equity": peak, "drawdown": 1.0 - eq / peak if peak > 0 else 0.0,
            "liquidation_flag": liq_count,
            "event_type": "funding" if fnd_t[i] else "bar",
        })

    res.meta = {
        "total_signals": total_signals,
        "gate_binding": gate_binds,
        "gate_blocked": gate_blocked,
        "liquidations": liq_count,
        "bankruptcies": bankruptcies,
        "liquidation_unverified": True,
        "turnover": turnover,
        "final_equity": res.equity[-1]["equity"] if n else initial_equity,
    }
    return res
