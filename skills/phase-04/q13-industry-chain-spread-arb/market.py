"""Construct same-expiry ratio signals and point-in-time board-crush inputs."""

import re

import numpy as np
import pandas as pd


LEGS = ("Y", "M")
QUOTE_NUMBERS = ["close", "high", "low", "volume", "day_session_open", "limit_up", "limit_down"]


def load_market(root, cfg):
    raw = root / "data"
    catalog = pd.read_parquet(raw / "contract_catalog.parquet")
    start, end = map(pd.Timestamp, (cfg["input_start"], cfg["input_end"]))
    files = [raw / f"quotes_{year}.parquet" for year in range(start.year, end.year + 1)]
    quotes = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    if quotes.duplicated(["date", "symbol"]).any() or not quotes.date.between(start, end).all():
        raise ValueError("Quote dates or keys failed validation")
    quotes[QUOTE_NUMBERS] = quotes[QUOTE_NUMBERS].apply(pd.to_numeric, errors="raise")
    quotes = quotes.merge(catalog, how="left", on="symbol", validate="many_to_one")
    if quotes.contract_multiplier.isna().any():
        raise ValueError("Quote instrument missing from contract catalog")
    parts = quotes.symbol.str.extract(r"^([YMB])(\d{4})\.DCE$")
    if parts.isna().any().any():
        raise ValueError("Unexpected symbol format")
    quotes[["leg", "expiry"]] = parts
    for leg in LEGS:
        observed = quotes.loc[quotes.leg.eq(leg), "contract_multiplier"]
        if observed.empty or not observed.eq(cfg["legs"][leg]["tonnes_per_lot"]).all():
            raise ValueError(f"Contract multiplier disagreement for {leg}")
    calendars = [pd.DatetimeIndex(sorted(quotes.loc[quotes.leg.eq(leg), "date"].unique())) for leg in LEGS]
    if not calendars[0].equals(calendars[1]):
        raise ValueError("Y and M have different session calendars")
    calendar = calendars[0]
    in_lifetime = quotes.date.ge(quotes.listed_date) & quotes.date.le(quotes.last_trade_date)
    quotes["valid_close"] = (in_lifetime & quotes.volume.gt(0) & quotes.close.gt(0)
                             & np.isfinite(quotes.close) & quotes.close.between(quotes.low, quotes.high))
    quotes["valid_open"] = (in_lifetime & quotes.volume.gt(0) & quotes.day_session_open.gt(0)
                            & np.isfinite(quotes.day_session_open) & quotes.limit_down.gt(0)
                            & quotes.limit_up.gt(quotes.limit_down)
                            & quotes.day_session_open.between(quotes.low, quotes.high)
                            & quotes.day_session_open.between(quotes.limit_down, quotes.limit_up))
    specs = cfg["legs"]
    for leg in LEGS:
        tick = specs[leg]["tick_cny_per_tonne"]
        for price, flag in (("close", "valid_close"), ("day_session_open", "valid_open")):
            observed = quotes.loc[quotes.leg.eq(leg) & quotes[flag], price] / tick
            if not np.isclose(observed, observed.round(), rtol=0, atol=1e-8).all():
                raise ValueError(f"Price increment disagreement for {leg} {price}")

    books = {(date, expiry): {row.leg: row for row in group.itertuples(index=False)}
             for (date, expiry), group in quotes.groupby(["date", "expiry"], sort=False)}
    expiries = set(quotes.loc[quotes.leg.eq("Y"), "expiry"]) & set(quotes.loc[quotes.leg.eq("M"), "expiry"])
    maturity = {expiry: pd.Timestamp(f"20{expiry[:2]}-{expiry[2:]}-01") for expiry in sorted(expiries)
                if int(expiry[2:]) in cfg["delivery_months"]}
    cutoff = {expiry: month - pd.Timedelta(days=cfg["roll_days_before_delivery_month"])
              for expiry, month in maturity.items()}
    active = pd.Series([next((expiry for expiry, date_limit in cutoff.items() if date < date_limit), None)
                        for date in calendar], index=calendar, name="expiry")
    if active.isna().any() or not active.is_monotonic_increasing:
        raise ValueError("Calendar roll rule cannot map every trading day")

    panels = {}
    for expiry in maturity:
        lookup = quotes[quotes.expiry.eq(expiry)].set_index(["date", "leg"])
        panels[expiry] = signal_panel(calendar, lookup, cfg)
    signal = pd.concat([pd.DataFrame({"expiry": expiry}, index=dates.index).join(panels[expiry])
                        for expiry, dates in active.groupby(active, sort=False)]).sort_index()
    signal.index.name = "date"
    if not signal.index.equals(calendar):
        raise ValueError("Signal calendar mismatch")
    qa = {"quote_rows": len(quotes), "sessions": len(calendar), "contracts_by_leg":
          quotes.groupby("leg").symbol.nunique().to_dict(), "outside_lifetime": int((~in_lifetime).sum()),
          "actual_open_rows_by_leg": quotes.groupby("leg").valid_open.sum().to_dict(),
          "actual_close_rows_by_leg": quotes.groupby("leg").valid_close.sum().to_dict(),
          "ratio_valid_sessions": int(signal.log_ratio.notna().sum()),
          "signal_valid_sessions": int(signal.z.notna().sum()),
          "margin_classified_on_valid_signal_sessions": int((signal.z.notna() & signal.margin_class.notna()).sum()),
          "first_session": str(calendar[0].date()), "last_session": str(calendar[-1].date())}
    return signal, panels, books, qa


def signal_panel(calendar, quotes, cfg):
    panel = pd.DataFrame(index=calendar)
    for leg in (*LEGS, "B"):
        lookup = quotes[quotes.index.get_level_values("leg") == leg].droplevel("leg").reindex(calendar)
        panel[f"close_{leg}"] = lookup.close.where(lookup.valid_close.eq(True))
        panel[f"volume_{leg}"] = lookup.volume
        panel[f"open_{leg}"] = lookup.day_session_open.where(lookup.valid_open.eq(True))
    panel["log_ratio"] = np.log(panel.close_Y / panel.close_M)
    past_ratio = panel.log_ratio.shift().rolling(cfg["ratio_window_sessions"])
    panel["ratio_mean"] = past_ratio.mean()
    panel["ratio_std"] = past_ratio.std(ddof=1).where(lambda s: s > 0)
    panel["z"] = (panel.log_ratio - panel.ratio_mean) / panel.ratio_std
    panel["entry_liquid"] = panel[["volume_Y", "volume_M"]].ge(cfg["min_signal_volume_lots"]).all(axis=1)
    output_value = cfg["oil_yield"] * panel.close_Y + cfg["meal_yield"] * panel.close_M
    gross_margin = output_value - panel.close_B
    date_of_close = pd.Series(calendar, index=calendar)
    panel["margin_asof_date"] = date_of_close.where(gross_margin.notna()).shift()
    panel["margin_lag"] = gross_margin.shift()
    margin_ref = gross_margin.shift(2).rolling(cfg["margin_reference_sessions"])
    for label, q in zip(("lo", "hi"), cfg["margin_quantiles"]):
        panel[f"margin_q_{label}"] = margin_ref.quantile(q)
    panel["margin_class"] = classify(panel.margin_lag, panel.margin_q_lo, panel.margin_q_hi)
    # Price-only control uses the same ranks and only dates with a valid third-leg quote.
    output_value = output_value.where(gross_margin.notna())
    low, high = cfg["margin_quantiles"]
    past_output = output_value.shift(2).rolling(cfg["margin_reference_sessions"])
    panel["output_class"] = classify(output_value.shift(), past_output.quantile(low), past_output.quantile(high))
    return panel


def classify(value, low, high):
    label = pd.Series(pd.NA, index=value.index, dtype="string")
    eligible = value.notna() & low.notna() & high.notna() & low.lt(high)
    label.loc[eligible & value.lt(low)] = "low"
    label.loc[eligible & value.gt(high)] = "high"
    label.loc[eligible & value.between(low, high)] = "middle"
    return label


def acquisition_audit(root):
    rows = []
    for path in sorted((root / "data").glob("*.parquet")):
        if not re.match(r"^(inventory|warehouse|spot_profit)_", path.name):
            continue
        frame = pd.read_parquet(path)
        if frame.empty:
            rows.append({"file": path.name, "rows": 0, "fields": ",".join(frame.columns)})
            continue
        key = "underlying_symbol"
        for label, group in frame.groupby(key, dropna=False):
            rows.append({"file": path.name, "product": label, "rows": len(group),
                         "first": group.date.min(), "last": group.date.max(), "fields": ",".join(group.columns)})
    return pd.DataFrame(rows)
