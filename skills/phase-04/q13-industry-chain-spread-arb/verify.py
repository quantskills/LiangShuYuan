"""Reconcile signals, raw opening prices, trade and account records independently."""

import numpy as np
import pandas as pd


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_inputs(root, signals, tables, cfg):
    raw = pd.concat([pd.read_parquet(root / 'data' / f'quotes_{year}.parquet')
                     for year in range(pd.Timestamp(cfg['input_start']).year, pd.Timestamp(cfg['input_end']).year + 1)])
    fills, trades, daily = (tables[k] for k in ("fills", "trades", "daily"))
    quote = fills.merge(raw, on=["date", "symbol"], validate="many_to_one", suffixes=("", "_raw"), how="left")
    require(quote.day_session_open.notna().all(), "Fill quote missing")
    require(quote.reference_open.eq(quote.day_session_open).all(), "Fill does not match raw day-session open")
    require(quote.date.gt(quote.signal_date).all(), "A fill predates its order")
    require(quote.volume.gt(0).all(), "No traded volume in fill contract on the execution date")
    require(quote.modeled_fill.between(quote.limit_down_raw, quote.limit_up_raw).all(), "Modeled fill outside the trading band")
    require(quote.leg.isin(["Y", "M"]).all(), "Non-trading leg is present in the account")
    grouped = quote.groupby(["trade_id", "action"])
    require(grouped.leg.agg(set).map(lambda legs: legs == {"M", "Y"}).all(), "An order lacks two distinct legs")
    require(quote.groupby(["trade_id", "action"]).size().eq(2).all(), "An order has incorrect number of fills")
    require(quote.groupby(["trade_id", "leg"]).qty.sum().eq(0).all(), "A trade leaves residual lots")
    opens = quote[quote.action.eq("open")].copy()
    expected = signals.index[signals.index.get_indexer(opens.signal_date) + 1]
    require(opens.date.eq(expected).all(), "Opening order was not filled on the next session")
    require((opens.symbol.str[1:5].to_numpy() == signals.loc[opens.signal_date, "expiry"].to_numpy()).all(),
            "Opening order mismatches the chosen same-month contract")
    for leg, spec in cfg["legs"].items():
        sub = quote[quote.leg.eq(leg)]
        required_fee = sub.qty.abs() * spec["fee_cny_per_lot_per_side"]
        require(np.allclose(sub.fee, required_fee, atol=1e-9, rtol=0), "Fee mismatch")
        tick_move = np.sign(sub.qty) * spec["tick_cny_per_tonne"] * cfg["primary_ticks_per_fill"]
        require(sub.modeled_fill.eq(sub.reference_open + tick_move).all(), "Slippage mismatch")
        require(sub.multiplier.eq(spec["tonnes_per_lot"]).all(), "Fill multiplier mismatch")
    # Signed purchase and sale cashflows at modeled fill prices independently imply net P&L.
    quote["fill_cashflow"] = -quote.qty * quote.multiplier * quote.modeled_fill - quote.fee
    direct = quote.groupby("trade_id").fill_cashflow.sum().reindex(trades.trade_id)
    require(np.allclose(direct, trades.net, atol=1e-6, rtol=0), "Trades do not reconcile to two-leg fill cashflows")
    period_pnl = trades.groupby(["phase", "strategy"]).net.sum()
    for key, series in daily.groupby(["phase", "strategy"]):
        multileg = series.gross_Y + series.gross_M - series.fee - series.slippage
        require(np.allclose(series.net, multileg, atol=1e-8, rtol=0), "Daily P&L does not reconcile")
        require(np.allclose(series.equity, cfg["initial_equity_cny"] + multileg.cumsum(), atol=1e-6, rtol=0),
                "Equity does not reconcile")
        require(np.isclose(period_pnl.get(key, 0), series.net.sum(), atol=1e-6, rtol=0), "Trades and equity disagree")
        require(series.iloc[-1][["qty_Y", "qty_M"]].eq(0).all(), "Nonzero exposure at end of phase")

    closing_matrix = raw.pivot(index="date", columns="symbol", values="close").reindex(signals.index)
    index_of = {date: i for i, date in enumerate(signals.index)}
    for trade in trades.itertuples():
        i = index_of[trade.signal_date]
        y, m, b = [f"{leg}{trade.expiry}.DCE" for leg in ("Y", "M", "B")]
        ys, ms = closing_matrix[y], closing_matrix[m]
        history = np.log(ys.iloc[i - cfg["ratio_window_sessions"]:i] / ms.iloc[i - cfg["ratio_window_sessions"]:i])
        z = (np.log(ys.iloc[i] / ms.iloc[i]) - history.mean()) / history.std(ddof=1)
        require(np.isclose(trade.entry_z, z, atol=1e-8, rtol=0), "Ratio z does not match strict prior window")
        size = (cfg["oil_lots"] * ys.iloc[i] * cfg["legs"]["Y"]["tonnes_per_lot"] /
                (ms.iloc[i] * cfg["legs"]["M"]["tonnes_per_lot"]))
        require(abs(trade.qty_M) == int(np.floor(size + 0.5)) and abs(trade.qty_Y) == cfg["oil_lots"],
                "Hand count does not match knowable close-price ratio")
        require(np.sign(trade.qty_Y) == -np.sign(z) == -np.sign(trade.qty_M), "Incorrect mean-reversion direction")
        if trade.strategy == "B1":
            margin = cfg["oil_yield"] * ys + cfg["meal_yield"] * ms - closing_matrix[b]
            lo, hi = margin.iloc[i - cfg["margin_reference_sessions"] - 1:i - 1].quantile(cfg["margin_quantiles"])
            row = signals.loc[trade.signal_date]
            require(row.margin_asof_date == signals.index[i - 1] and lo <= margin.iloc[i - 1] <= hi,
                    "B1 signal did not use the previous observable same-expiry margin")
            require(np.isclose(row.margin_lag, margin.iloc[i - 1], atol=1e-8, rtol=0), "Margin source quote mismatch")
    return {"passed": True, "fills_checked": len(fills), "closed_packages_checked": len(trades),
            "account_days_checked": len(daily), "B1_margin_entries_checked": int(trades.strategy.eq("B1").sum())}
