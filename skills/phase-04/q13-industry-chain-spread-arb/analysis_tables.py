"""Diagnostics for the frozen strategy and attribution of changes versus B0."""

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller, coint


def performance(tables, cfg):
    daily, trades, fills, decisions = (tables[k] for k in ("daily", "trades", "fills", "decisions"))
    rows, costs, by_year = [], [], []
    initial = cfg["initial_equity_cny"]
    for (phase, strategy), account in daily.groupby(["phase", "strategy"], sort=False):
        history = trades[(trades.phase == phase) & (trades.strategy == strategy)]
        tickets = fills[(fills.phase == phase) & (fills.strategy == strategy)]
        events = decisions[(decisions.phase == phase) & (decisions.strategy == strategy)]
        e = np.r_[initial, account.equity.to_numpy()]
        dd = e / np.maximum.accumulate(e) - 1
        gross = account[["gross_Y", "gross_M"]].sum().sum()
        fees, slippage = account[["fee", "slippage"]].sum()
        row = {"phase": phase, "strategy": strategy, "trades": len(history), "gross_cny": gross,
               "fees_cny": fees, "slippage_cny": slippage, "net_cny": account.net.sum(),
               "period_return_pct": 100 * (e[-1] / initial - 1), "max_drawdown_pct": -100 * dd.min(),
               "positive_pct": 100 * history.net.gt(0).mean(), "target_exits": int(history.exit_reason.eq("target").sum()),
               "stop_exits": int(history.exit_reason.eq("stop").sum()),
               "time_exits": int(history.exit_reason.eq("time_limit").sum()),
               "roll_exits": int(history.exit_reason.eq("roll_close").sum()),
               "median_hold_sessions": history.holding_sessions.median(),
               "held_sessions": int(account.qty_Y.ne(0).sum()),
               "peak_marked_notional_cny": account.open_notional.max(),
               "stale_marks": int(account.stale_mark.sum()), "unfilled_attempts": int(events.status.eq("unfilled").sum())}
        rows.append(row)
        tick_total = tickets.one_tick_cost.sum()
        tick_scenarios = cfg["cost_scenarios_ticks_per_fill"]
        scenarios = [(1, ticks) for ticks in tick_scenarios]
        scenarios.append((cfg["stress_fee_multiplier"], max(tick_scenarios)))
        for fee_multiplier, ticks in scenarios:
            costs.append({"phase": phase, "strategy": strategy, "ticks_per_fill": ticks,
                          "fee_multiplier": fee_multiplier, "gross_cny": gross,
                          "fee_cny": fees * fee_multiplier, "slippage_cny": tick_total * ticks,
                          "net_cny": gross - fees * fee_multiplier - tick_total * ticks})
        for year, segment in account.groupby(account.date.dt.year):
            settled = history[history.exit_date.dt.year.eq(year)]
            by_year.append({"phase": phase, "strategy": strategy, "year": year,
                            "settled_trades": len(settled), "net_cny": segment.net.sum(),
                            "cost_cny": segment[["fee", "slippage"]].sum().sum()})
    return pd.DataFrame(rows), pd.DataFrame(costs), pd.DataFrame(by_year)


def signal_diagnostics(signals, cfg):
    rows = []
    for phase, (start, end) in cfg["phases"].items():
        section = signals.loc[start:end]
        for expiry, block in section.groupby("expiry", sort=False):
            data = block[["log_ratio", "close_Y", "close_M"]].dropna()
            # Do not stitch levels or returns across a contract switch or an internal missing quote.
            if len(data) != len(block) or len(data) < 40:
                continue
            logs = np.log(data[["close_Y", "close_M"]])
            adf = adfuller(data.log_ratio, regression="c", autolag="AIC")
            corr = logs.diff().corr().iloc[0, 1]
            lag, lead = data.log_ratio.iloc[:-1].to_numpy(), data.log_ratio.iloc[1:].to_numpy()
            ar = np.polyfit(lag, lead, 1)[0]
            eg_stat, eg_p, _ = coint(logs.close_Y, logs.close_M, trend="c", autolag="AIC")
            rows.append({"phase": phase, "expiry": expiry, "first": block.index[0], "last": block.index[-1],
                         "sessions": len(data), "return_correlation": corr, "adf_p_fixed_ratio": adf[1],
                         "adf_p_Y": adfuller(logs.close_Y, autolag="AIC")[1],
                         "adf_p_M": adfuller(logs.close_M, autolag="AIC")[1],
                         "ar1": ar, "half_life_sessions": -np.log(2) / np.log(ar) if 0 < ar < 1 else np.nan,
                         "mean_oil_meal_ratio": (data.close_Y / data.close_M).mean(),
                         "eg_stat_exploratory": eg_stat, "eg_p_exploratory": eg_p})
    return pd.DataFrame(rows)


def comparisons(tables, signals, cfg):
    trades, decisions = tables["trades"], tables["decisions"]
    enriched = trades.merge(signals[["margin_class", "margin_lag", "margin_asof_date", "margin_q_lo", "margin_q_hi",
                                    "close_Y", "close_M"]], left_on="signal_date", right_index=True, validate="many_to_one")
    lots = enriched.qty_Y.abs() * cfg["legs"]["Y"]["tonnes_per_lot"]
    meal = enriched.qty_M.abs() * cfg["legs"]["M"]["tonnes_per_lot"]
    signal_y, signal_m = lots * enriched.close_Y, meal * enriched.close_M
    entry_y, entry_m = lots * enriched.entry_open_Y, meal * enriched.entry_open_M
    enriched["ideal_M_lots"] = signal_y / (cfg["legs"]["M"]["tonnes_per_lot"] * enriched.close_M)
    enriched["signal_abs_net_notional_pct_of_gross"] = 100 * abs(signal_y - signal_m) / (signal_y + signal_m)
    enriched["entry_signed_net_notional_cny"] = np.sign(enriched.qty_Y) * (entry_y - entry_m)
    enriched["entry_abs_net_notional_pct_of_gross"] = 100 * abs(entry_y - entry_m) / (entry_y + entry_m)
    b0 = enriched[enriched.strategy.eq("B0")]
    b1 = enriched[enriched.strategy.eq("B1")]
    selected = ["phase", "signal_date", "trade_id", "net", "exit_reason"]
    compare = (b0[selected].merge(b1[selected], how="outer", on=["phase", "signal_date"],
                                  suffixes=("_B0", "_B1"), validate="one_to_one", indicator=True)
               .rename(columns={"_merge": "set"}))
    compare["set"] = compare["set"].cat.rename_categories({"left_only": "B0_only", "right_only": "B1_only", "both": "both"})
    compare = compare.merge(signals[["expiry", "z", "margin_class", "margin_lag", "margin_asof_date"]],
                            left_on="signal_date", right_index=True, validate="many_to_one")
    b1_events = decisions.loc[decisions.strategy.eq("B1") & decisions.action.eq("candidate"),
                              ["phase", "signal_date", "status", "detail"]]
    compare = compare.merge(b1_events, on=["phase", "signal_date"], validate="one_to_one", how="left")
    compare["net_difference_B1_minus_B0"] = compare.net_B1.fillna(0) - compare.net_B0.fillna(0)
    matched = (b0.assign(margin_class=b0.margin_class.fillna("unavailable"), hit=b0.exit_reason.eq("target"))
               .groupby(["phase", "margin_class"], sort=False).agg(trades=("net", "size"),
                target_exits=("hit", "sum"), net_cny=("net", "sum"), mean_trade_cny=("net", "mean"),
                median_hold_sessions=("holding_sessions", "median")).reset_index())
    return enriched, compare, matched


def block_ci(daily, cfg):
    pnl = daily[daily.phase.eq("holdout")].pivot(index="date", columns="strategy", values="net")
    delta = (pnl.B1 - pnl.B0).to_numpy()
    size, block, draws = len(delta), 20, 5000
    rng = np.random.default_rng(182)
    starts = rng.integers(0, size, size=(draws, int(np.ceil(size / block))))
    indices = ((starts[:, :, None] + np.arange(block)) % size).reshape(draws, -1)[:, :size]
    result = delta[indices].sum(axis=1)
    return {"sessions": size, "block_sessions": block, "draws": draws,
            "delta_cny": float(delta.sum()), "interval_cny": np.quantile(result, [0.025, 0.975]).tolist(),
            "delta_per_initial_equity_pct": float(100 * delta.sum() / cfg["initial_equity_cny"])}


def case_study(trades, panels):
    chosen = trades[trades.phase.eq("holdout") & trades.strategy.eq("B0")].sort_values(["net", "signal_date"]).iloc[0]
    panel = panels[chosen.expiry]
    first = max(0, panel.index.get_loc(chosen.signal_date) - 15)
    last = panel.index.get_loc(chosen.exit_date) + 21
    series = panel.iloc[first:last][["close_Y", "close_M", "log_ratio", "margin_asof_date", "margin_lag", "margin_class"]].copy()
    series["oil_meal_ratio"] = np.exp(series.log_ratio)
    series["z_entry_anchor"] = (series.log_ratio - chosen.entry_mean) / chosen.entry_std
    series["as_of_stage"] = np.select([series.index <= chosen.signal_date, series.index <= chosen.exit_date],
                                       ["at_signal_or_earlier", "during_position"], default="after_trade")
    return chosen, series.rename_axis("date").reset_index()
