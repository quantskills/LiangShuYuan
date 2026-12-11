from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, time
from math import exp, floor, log, pi, sqrt
import re
from zoneinfo import ZoneInfo

INITIAL = 1_000_000
MULTIPLIER = 5
MONTHS = ("January", "March", "May", "June", "July", "September", "October", "December")


def as_date(day):
    return datetime.strptime(day, "%Y%m%d").date()


def liquid(chain, day, legs, minimum):
    return all((row := chain.get((day, leg))) and row["volume"] >= minimum and row["close"] > 0
               for leg, _ in legs)


def straddle(pair):
    return tuple((leg, 1) for leg in pair)


def butterfly(pair):
    call, put = pair
    return ((call, -1), (put, -1),
            ((call[0], "C", call[2] + 100), 1),
            ((put[0], "P", put[2] - 100), 1))


def window(id_, known, legs, orders):
    return dict(id=id_, known=known, legs=legs, orders=orders)


def build_schedules(days, test, atm, chain, features, root):
    arms = ("FLY_FIXED", "FLY_VEGA_5000", "FLY_VEGA_TIER", "FLY_VRP", "FLY_VRP_VEGA",
            "TERM_LONG_NEAR", "TERM_LONG_FAR", "FOMC_LONG_HOLD", "FOMC_LONG_STAGE",
            "FOMC_SHORT_ONCE", "FOMC_SHORT_STAGE")
    schedules = {arm: [] for arm in arms}
    by_day = defaultdict(list)
    for (day, _), quote in atm.items():
        by_day[day].append(quote)
    all_index = {day: i for i, day in enumerate(days)}

    def choose(known, min_dte=15):
        near = min((q for q in by_day[known] if q["traded"] and min_dte <= q["dte"] <= 60),
                   key=lambda q: (abs(q["dte"] - 30), q["dte"], q["contract"]), default=None)
        return near if near and liquid(chain, known, butterfly(near["pair"]), 10) else None

    for i in range(0, len(test) - 4, 5):
        entry, exit_ = test[i], test[i + 4]
        known = days[all_index[entry] - 2]
        near = choose(known)
        f = features.get(entry, {})
        id_ = f"W{entry}"
        if near:
            legs = butterfly(near["pair"])
            item = window(id_, known, legs, {entry: 10, exit_: 0})
            for arm in arms[:5]:
                if "VRP" not in arm or (f.get("vrp_gate") and f["near"]["contract"] == near["contract"]):
                    schedules[arm].append(item)
        if f.get("term_gate"):
            near_legs, far_legs = (straddle(f[tenor]["pair"]) for tenor in ("near", "far"))
            if all(liquid(chain, known, legs, 10) for legs in (near_legs, far_legs)):
                for arm, legs in zip(arms[5:7], (near_legs, far_legs)):
                    schedules[arm].append(window(id_, known, legs, {entry: 10, exit_: 0}))

    html = (root / "raw/fomc_schedule_announced_20240809.html").read_text()
    section = html.split("<p>For 2025:</p>", 1)[1].split("<p>For 2026:</p>", 1)[0]
    events = []
    for month_number, month in zip((1,3,5,6,7,9,10,12), MONTHS):
        last_days = re.findall(rf"Wednesday, {month} (\d{{1,2}})", section)
        assert len(last_days) == 1, (month, section[:1000])
        event_date = date(2025, month_number, int(last_days[0]))
        event = datetime.combine(event_date, time(14), ZoneInfo("America/New_York")).astimezone(ZoneInfo("Asia/Shanghai"))
        index = bisect_left(test, event.strftime("%Y%m%d"))
        post, pre, stage, entry = test[index], test[index - 1], test[index - 3], test[index - 6]
        known = days[all_index[entry] - 2]
        # A scheduled exit must leave at least five calendar days until the listed expiry.
        min_dte = max(15, (as_date(post) - as_date(known)).days + 5)
        near = choose(known, min_dte)
        observations = {}
        for label, day in (("entry", entry), ("pre", pre), ("post", post)):
            quotes = [chain.get((day, leg), {}) for leg in near["pair"]] if near else []
            observations[f"{label}_same_strike_iv"] = (
                sum(q["iv"] for q in quotes) / 2
                if quotes and all(q.get("volume", 0) > 0 and q.get("iv", 0) > 0 for q in quotes) else None
            )
        events.append(dict(event=event_date.isoformat(), beijing=event.isoformat(), signal=known,
                           entry=entry, stage=stage, pre=pre, post=post,
                           contract=near["contract"] if near else "", strike=near["pair"][0][2] if near else "",
                           **observations))
        if near:
            long, short = straddle(near["pair"]), butterfly(near["pair"])
            schedules["FOMC_LONG_HOLD"].append(window(event_date.isoformat(), known, long, {entry: 10, post: 0}))
            schedules["FOMC_LONG_STAGE"].append(window(event_date.isoformat(), known, long, {entry: 10, stage: -5, pre: 0}))
            schedules["FOMC_SHORT_ONCE"].append(window(event_date.isoformat(), known, short, {entry: 10, post: 0}))
            schedules["FOMC_SHORT_STAGE"].append(window(event_date.isoformat(), known, short, {entry: 5, stage: 5, post: 0}))
    return schedules, events


def price(chain, day, leg):
    quote = chain[day, leg]
    value = quote["close"] if quote["volume"] > 0 and quote["close"] > 0 else quote["settle"]
    assert value > 0, (day, leg, quote)
    return value


def package_vega(day, legs, chain, expiries, quotes):
    result = 0
    for leg, sign in legs:
        contract, _, strike = leg
        iv = chain.get((day, leg), {}).get("iv", 0)
        dte = (as_date(expiries[contract]) - as_date(day)).days
        if iv <= 0 or dte <= 0:
            return None
        forward = quotes[day, contract]["close"]
        t = dte / 365
        d1 = (log(forward / strike) + .5 * iv * iv * t) / (iv * sqrt(t))
        vega = exp(-.02*t - .5*d1*d1) / sqrt(2*pi) * forward * sqrt(t) * .01
        result += sign * MULTIPLIER * vega
    return result


def replay_options(days, test, chain, expiries, quotes, atm, limits, schedules):
    ledgers, fills, attempts = {}, [], []
    date_index = {day: i for i, day in enumerate(days)}
    for arm, windows in schedules.items():
        planned = {day: (item, change) for item in windows for day, change in item["orders"].items()}
        assert len(planned) == sum(len(w["orders"]) for w in windows)
        ledger = []
        position, holding, pending_exit = 0, None, None
        previous_mark = 0
        for day in test:
            known = days[date_index[day] - 2]
            traded_lots, premium, cashflow, opened, closed, stale = 0, 0, 0, 0, 0, 0
            item, order = planned.get(day, (holding, None))
            if holding and item is not holding:
                # Exiting the old package takes priority over opening a new window.
                if order is not None and order > 0:
                    attempts.append(dict(arm=arm, date=day, window=item["id"], target=order,
                                         prior=position, status="prior_window_pending"))
                item, order = holding, None
            if item and order is not None and order <= 0 and holding is item:
                pending_exit = 0 if order == 0 else max(0, position + order)
            target = position if pending_exit is None else pending_exit
            if item and order is not None and order > 0:
                target = position + order
            vega_budget, signal_vega = None, None
            if item and "VEGA" in arm and target:
                legs = item["legs"]
                atm_quote = atm.get((known, legs[0][0][0]))
                vega_budget = 5000
                if arm != "FLY_VEGA_5000":
                    if atm_quote is None or not atm_quote["traded"] or atm_quote["iv"] <= limits["iv_low"]:
                        vega_budget = 50
                signal_vega = package_vega(known, legs, chain, expiries, quotes)
                cap = 0 if signal_vega is None else floor(vega_budget / -signal_vega) if signal_vega < 0 else target
                target = min(target, cap)
            traded_item = item
            if item and target != position:
                delta = target - position
                legs = item["legs"]
                assert item["known"] <= known < day
                status = "no_executable_close"
                if liquid(chain, day, legs, abs(delta) * 20):
                    quotes_at_fill = [(leg, sign, chain[day, leg]["close"]) for leg, sign in legs]
                    unit_price = sum(sign * value for _, sign, value in quotes_at_fill)
                    if delta > 0 and len(legs) == 4 and not -100 < unit_price < 0:
                        status = "outside_fly_credit_limit"
                    else:
                        status = "filled"
                        for leg, sign, value in quotes_at_fill:
                            quantity = delta * sign
                            fills.append(dict(arm=arm, date=day, decision_no_later_than=known,
                                              selected_asof=item["known"], window=item["id"],
                                              contract=leg[0], side=leg[1], strike=leg[2], quantity=quantity,
                                              price=value, volume=chain[day, leg]["volume"],
                                              gross_cash=-quantity * value * MULTIPLIER))
                            cashflow -= quantity * value * MULTIPLIER
                            traded_lots += abs(quantity)
                            premium += abs(quantity) * value * MULTIPLIER
                        opened, closed = max(0, delta), max(0, -delta)
                attempts.append(dict(arm=arm, date=day, window=item["id"], target=target,
                                     prior=position, status=status))
                if status == "filled":
                    position = target
                    holding = item if position else None
                    if pending_exit is not None and position <= pending_exit:
                        pending_exit = None
            elif item and order is not None and order > 0:
                attempts.append(dict(arm=arm, date=day, window=item["id"], target=target,
                                     prior=position, status="vega_budget_no_trade"))
            if pending_exit == position:
                pending_exit = None
            mark = 0
            end_vega = 0
            if holding:
                legs = holding["legs"]
                assert day < expiries[legs[0][0][0]], (arm, day, holding)
                mark = position * sum(sign * price(chain, day, leg) * MULTIPLIER for leg, sign in legs)
                stale = sum(not liquid(chain, day, ((leg, sign),), 1) for leg, sign in legs)
                unit_vega = package_vega(day, legs, chain, expiries, quotes)
                end_vega = position * unit_vega if unit_vega is not None else None
            ledger.append(dict(date=day, known=known, window=traded_item["id"] if traded_item else "",
                               position=position, opened=opened, closed=closed, traded_lots=traded_lots,
                               premium_turnover=premium, gross=cashflow + mark - previous_mark,
                               mark=mark, cashflow=cashflow, stale_legs=stale, target=target,
                               vega_budget=vega_budget, signal_vega=signal_vega,
                               end_vega=end_vega))
            previous_mark = mark
        assert position == 0, (arm, position, holding)
        ledgers[arm] = ledger
    return ledgers, fills, attempts


def summarize_options(rows, ticks):
    equity = peak = INITIAL
    mdd = 0
    unit_cost = 2 + 2.5 * ticks
    for row in rows:
        cost = unit_cost * row["traded_lots"]
        equity += row["gross"] - cost
        peak = max(peak, equity)
        mdd = max(mdd, (peak - equity) / peak)
        if ticks == 1:
            row.update(cost=cost, net=row["gross"] - cost, equity=equity)
    lots = sum(r["traded_lots"] for r in rows)
    return dict(net_cny=equity - INITIAL, net_pct=(equity - INITIAL) / INITIAL * 100,
                mdd_pct=mdd * 100, gross_cny=sum(r["gross"] for r in rows), cost_cny=lots * unit_cost,
                traded_lots=lots, turnover_pct=sum(r["premium_turnover"] for r in rows) / INITIAL * 100,
                traded_windows=len({r["window"] for r in rows if r["opened"]}),
                opened_packages=sum(r["opened"] for r in rows),
                holding_days=sum(bool(r["position"]) for r in rows),
                stale_mark_days=sum(r["stale_legs"] > 0 for r in rows),
                negative_vega_peak=max((max(0, -r["end_vega"]) for r in rows if r["end_vega"] is not None), default=0))
