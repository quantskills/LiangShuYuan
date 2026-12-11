"""Two-leg next-session execution and marked-to-market accounts."""

from dataclasses import dataclass
from math import floor, isfinite

import numpy as np
import pandas as pd

from market import LEGS


@dataclass(frozen=True)
class Order:
    signal_date: pd.Timestamp
    expiry: str
    quantity: tuple[int, int]
    action: str
    reason: str
    z: float


@dataclass
class Position:
    trade_id: str
    order: Order
    index: int
    date: pd.Timestamp
    mean: float
    std: float
    opens: tuple[float, float]
    marks: tuple[float, float]
    costs: tuple[float, float]


def quantities(row, cfg):
    specs = cfg["legs"]
    oil_lots = cfg["oil_lots"]
    ideal = oil_lots * row.close_Y * specs["Y"]["tonnes_per_lot"] / (row.close_M * specs["M"]["tonnes_per_lot"])
    meal_lots = max(1, floor(ideal + 0.5))
    direction = 1 if row.z < 0 else -1
    return (direction * oil_lots, -direction * meal_lots), ideal


def simulate_fills(order, quotes, cfg):
    result = []
    for leg, qty in zip(LEGS, order.quantity):
        quote = quotes.get(leg)
        if quote is None or not quote.valid_open:
            return [], f"{leg}_missing_or_invalid_open"
        spec = cfg["legs"][leg]
        tick = spec["tick_cny_per_tonne"]
        ticks = cfg["primary_ticks_per_fill"]
        reference = quote.day_session_open
        signed_slippage = np.copysign(tick * ticks, qty)
        modeled_price = reference + signed_slippage
        if ((qty > 0 and reference >= quote.limit_up) or (qty < 0 and reference <= quote.limit_down)
                or not quote.limit_down <= modeled_price <= quote.limit_up):
            return [], f"{leg}_blocked_by_price_limit"
        size = spec["tonnes_per_lot"]
        result.append({"leg": leg, "symbol": quote.symbol, "qty": qty, "multiplier": size,
                       "reference_open": reference, "modeled_fill": modeled_price, "limit_up": quote.limit_up,
                       "limit_down": quote.limit_down,
                       "fee": abs(qty) * spec["fee_cny_per_lot_per_side"],
                       "one_tick_cost": abs(qty) * size * tick,
                       "slippage": abs(qty * signed_slippage) * size})
    return result, ""


def gross_price_change(quantity, before, after, cfg):
    return tuple(q * cfg["legs"][leg]["tonnes_per_lot"] * (b - a)
                 for leg, q, a, b in zip(LEGS, quantity, before, after))


def completed_trade(pos, order, date, index, execution, specs, fees, slippage):
    close_opens = tuple(fill["reference_open"] for fill in execution)
    gross = gross_price_change(pos.order.quantity, pos.opens, close_opens, specs)
    fee, slip = pos.costs[0] + fees, pos.costs[1] + slippage
    return {"trade_id": pos.trade_id, "expiry": pos.order.expiry, "signal_date": pos.order.signal_date,
            "entry_date": pos.date, "exit_signal_date": order.signal_date, "exit_date": date,
            "entry_z": pos.order.z, "exit_z": order.z, "entry_mean": pos.mean, "entry_std": pos.std,
            "exit_reason": order.reason, "holding_sessions": index - pos.index,
            "qty_Y": pos.order.quantity[0], "qty_M": pos.order.quantity[1],
            "entry_open_Y": pos.opens[0], "entry_open_M": pos.opens[1],
            "exit_open_Y": close_opens[0], "exit_open_M": close_opens[1],
            "gross_Y": gross[0], "gross_M": gross[1], "gross": sum(gross),
            "fee": fee, "slippage": slip, "net": sum(gross) - fee - slip}


def exit_decision(pos, row, next_expiry, index, size, cfg):
    held_z = (row.log_ratio - pos.mean) / pos.std if row.expiry == pos.order.expiry else np.nan
    signed = np.sign(pos.order.quantity[0]) * held_z
    if index + 1 == size - 1:
        return "phase_end", held_z
    if next_expiry != pos.order.expiry:
        return "roll_close", held_z
    if not isfinite(signed):
        return "invalid_signal_price", held_z
    if signed <= cfg["stop_signed_z"]:
        return "stop", held_z
    if signed >= cfg["target_signed_z"]:
        return "target", held_z
    if index + 1 - pos.index >= cfg["max_holding_sessions"]:
        return "time_limit", held_z
    return "", held_z


def simulate(phase, strategy, signals, books, cfg):
    dates = signals.index
    initial = cfg["initial_equity_cny"]
    equity = initial
    position = pending = None
    trades, ledger, fills, decisions = [], [], [], []
    gate_column = {"B0": None, "B1": "margin_class", "output_control": "output_class"}[strategy]
    context = {"phase": phase, "strategy": strategy}
    for index, row in enumerate(signals.itertuples()):
        date = row.Index
        gross = (0.0, 0.0)
        fee = slip = 0.0
        mark_stale = False
        if pending is not None:
            execution, reason = simulate_fills(pending, books.get((date, pending.expiry), {}), cfg)
            decisions.append({**context, "date": date, "signal_date": pending.signal_date,
                              "expiry": pending.expiry, "action": pending.action, "reason": pending.reason,
                              "status": "filled" if execution else "unfilled", "detail": reason})
            if execution:
                fee = sum(fill["fee"] for fill in execution)
                slip = sum(fill["slippage"] for fill in execution)
                opens = tuple(fill["reference_open"] for fill in execution)
                if pending.action == "open":
                    model = signals.loc[pending.signal_date]
                    trade_id = f"{phase}-{strategy}-{len(trades) + 1:03d}"
                    position = Position(trade_id, pending, index, date, model.ratio_mean,
                                        model.ratio_std, opens, opens, (fee, slip))
                else:
                    trade_id = position.trade_id
                    gross = gross_price_change(position.order.quantity, position.marks, opens, cfg)
                    trades.append({**context, **completed_trade(position, pending, date, index, execution, cfg, fee, slip)})
                    position = None
                fills.extend({**context, "trade_id": trade_id, "date": date, "signal_date": pending.signal_date,
                              "action": pending.action, "reason": pending.reason, **fill} for fill in execution)
            if execution or pending.action == "open":
                pending = None

        open_quantities = (0, 0) if position is None else position.order.quantity
        open_notional = 0.0
        if position is not None:
            active_quotes = books.get((date, position.order.expiry), {})
            marks = list(position.marks)
            for i, leg in enumerate(LEGS):
                quote = active_quotes.get(leg)
                if quote is None or not quote.valid_close:
                    mark_stale = True
                else:
                    marks[i] = quote.close
            if gross != (0.0, 0.0):
                raise AssertionError("Cannot exit one package and keep a different one the same open")
            gross = gross_price_change(open_quantities, position.marks, marks, cfg)
            position.marks = tuple(marks)
            open_notional = sum(abs(q) * m * cfg["legs"][leg]["tonnes_per_lot"]
                                for leg, q, m in zip(LEGS, open_quantities, marks))
        pnl = sum(gross) - fee - slip
        equity += pnl
        ledger.append({**context, "date": date, "active_expiry": row.expiry,
                       "held_expiry": position.order.expiry if position else "", "qty_Y": open_quantities[0],
                       "qty_M": open_quantities[1], "stale_mark": mark_stale, "open_notional": open_notional,
                       "gross_Y": gross[0], "gross_M": gross[1], "fee": fee, "slippage": slip,
                       "net": pnl, "equity": equity})
        if index + 1 == len(dates) or pending is not None:
            continue
        next_expiry = signals.expiry.iloc[index + 1]
        if position is not None:
            why, z = exit_decision(position, row, next_expiry, index, len(dates), cfg)
            if why:
                pending = Order(date, position.order.expiry, tuple(-q for q in open_quantities), "close", why, z)
            continue
        if (index + 1 == len(dates) - 1 or row.expiry != next_expiry or not row.entry_liquid
                or not cfg["entry_abs_z"] <= abs(row.z) < abs(cfg["stop_signed_z"])):
            continue

        lots, ideal = quantities(row, cfg)
        condition = getattr(row, gate_column) if gate_column else "middle"
        allowed = pd.notna(condition) and condition == "middle"
        decisions.append({**context, "date": date, "signal_date": date, "expiry": row.expiry,
                          "action": "candidate", "status": "order" if allowed else "blocked", "z": row.z,
                          "detail": condition if pd.notna(condition) else "unavailable", "margin_class": row.margin_class,
                          "output_class": row.output_class, "margin_lag": row.margin_lag,
                          "ideal_M_lots": ideal, "qty_Y": lots[0], "qty_M": lots[1]})
        if allowed:
            pending = Order(date, row.expiry, lots, "open", "ratio_deviation", row.z)

    if position is not None:
        raise RuntimeError(f"Unclosed position at {phase}/{strategy}; inspect actual quote and price limits")
    return {key: pd.DataFrame(records) for key, records in (("trades", trades), ("daily", ledger),
                                                            ("fills", fills), ("decisions", decisions))}
