from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
import importlib.util
import json
from math import floor, log, sqrt
from pathlib import Path
from statistics import stdev

from options import build_schedules, replay_options, summarize_options

ROOT = Path(__file__).resolve().parent
PREVIOUS = ROOT.parent / "pta-trend-filter-iv-hv-2025-20261111"
SPEC = importlib.util.spec_from_file_location("pta_frozen", PREVIOUS / "run_backtest.py")
pta = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pta)
OUT = ROOT / "out"
CONTROLS = ("FIXED", "HV", "IV", "IV_HV", "HV_2LOT", "IV_2LOT")
GATES = ("TERM", "VRP", "TERM_VRP")
TICKS = (0, 1, 2, 4)


def as_date(day):
    return date.fromisoformat(pta.iso(day))


def quantile(values, q):
    values = sorted(values)
    index = q * (len(values) - 1)
    low = floor(index)
    return values[low] + (index - low) * (values[min(low + 1, len(values) - 1)] - values[low])


def load_chain(days, quotes):
    month_days = defaultdict(list)
    for day in days:
        month_days[int(day[:6])].append(day)
    month_days[202601] = ["202601"+str(d).zfill(2) for d in (5,6,7,8,9,12,13,14,15)]
    month_days[202602] = ["202602"+str(d).zfill(2) for d in (2,3,4,5,6,9,10,11,12,13)]
    chain = {}
    expiries = {}
    atm = {}
    for day in days:
        base = pta.historical if day < "20250101" else PREVIOUS / "raw"
        rows = pta.parse(base / f"{day}-Option.txt.gz", pta.option_pattern)
        for raw, row in rows.items():
            short, side, strike = pta.option_pattern.fullmatch(raw).groups()
            contract = pta.standard(day, short)
            month = 200000 + int(contract[2:6])
            year, mm = divmod(month, 100)
            prev = (year if mm > 1 else year - 1) * 100 + (mm - 1 if mm > 1 else 12)
            if prev not in month_days or len(month_days[prev]) < 3 or (day, contract) not in quotes:
                continue
            if contract not in expiries:
                expiries[contract] = pta.expiry_for(month, month_days)
            option = (contract, side, int(strike))
            iv = row["隐含波动率"]
            chain[day, option] = dict(close=float(row["今收盘"]), settle=float(row["今结算"]),
                                      volume=int(row["成交量(手)"]), iv=float(iv) / 100 if iv else 0)
        strikes = defaultdict(list)
        for raw in rows:
            short, side, strike = pta.option_pattern.fullmatch(raw).groups()
            contract = pta.standard(day, short)
            if side == "C" and (day, (contract, "P", int(strike))) in chain:
                strikes[contract].append(int(strike))
        for contract, common in strikes.items():
            future = quotes[day, contract]["close"]
            strike = min(common, key=lambda k: (abs(k - future), k))
            pair = tuple((contract, side, strike) for side in "CP")
            if all((day, leg) in chain for leg in pair):
                call, put = [chain[day, leg] for leg in pair]
                dte = (as_date(expiries[contract]) - as_date(day)).days
                atm[day, contract] = dict(contract=contract, pair=pair, dte=dte,
                                          iv=(call["iv"] + put["iv"]) / 2,
                                          traded=all(r["iv"] > 0 and r["volume"] > 0 for r in (call, put)))
    return chain, expiries, atm


def make_features(days, risks, atm, quotes):
    result = {}
    by_day = defaultdict(list)
    for (day, _), entry in atm.items():
        by_day[day].append(entry)
    for i, day in enumerate(days[23:], 23):
        risk = risks[day]
        known = days[i - 2]
        assert known == risk["iv_date"] < risk["signal_date"] < day
        near = atm.get((known, risk["target_contract"]))
        if not near or not (near["traded"] and risk["iv"] is not None):
            continue
        assert abs(near["iv"] - risk["iv"]) < 1e-12
        far = min((a for a in by_day[known] if a["traded"] and 46 <= a["dte"] <= 100
                   and a["dte"] >= near["dte"] + 20),
                  key=lambda a: (abs(a["dte"] - 65), a["contract"]), default=None)
        history = [quotes.get((d, near["contract"]), {}).get("close", 0) for d in days[i-22:i-1]]
        rv = stdev(log(b/a) for a, b in zip(history, history[1:])) * sqrt(252) if min(history) > 0 else None
        result[day] = dict(known=known, near=near, far=far, rv=rv,
                           slope=near["iv"] - far["iv"] if far else None,
                           vrp=near["iv"] - rv if rv is not None else None,
                           variance_gap=near["iv"]**2 - rv**2 if rv is not None else None)
    return result


def evaluate_flags(features):
    train = [f for day, f in features.items() if day.startswith("2024") and f["rv"] is not None]
    limits = dict(
        count=len(train),
        iv_low=quantile([f["near"]["iv"] for f in train], .4),
        iv_high=quantile([f["near"]["iv"] for f in train], .7),
        rv_high=quantile([f["rv"] for f in train], .8),
        variance_gap=quantile([f["variance_gap"] for f in train], .7),
        term=.02,
    )
    for f in features.values():
        f["term_gate"] = f["slope"] is not None and f["slope"] >= limits["term"]
        f["vrp_gate"] = bool(f["rv"] is not None and f["near"]["iv"] >= limits["iv_high"]
                             and f["rv"] <= limits["rv_high"]
                             and f["variance_gap"] >= max(0, limits["variance_gap"]))
    return limits


def replay_futures(control, features, quotes, arm):
    old_contract, old_lots = None, 0
    ledger = []
    for ref in control:
        day, signal_day, target = (ref[key] for key in ("date", "signal_date", "target_contract"))
        f = features.get(day, {})
        term, vrp = f.get("term_gate", False), f.get("vrp_gate", False)
        active = (arm != "VRP" and term) or (arm != "TERM" and vrp)
        desired = ref["desired_lots"]
        if active and desired:
            desired = ref["target_dir"] * max(1, floor(abs(desired) * .75))
        bars = {c: pta.r56.quote(quotes, day, c) for c in {target, old_contract} if c}
        blocked = any(not b["limit_down"] < b["day_session_open"] < b["limit_up"] for b in bars.values())
        assert blocked == ref["blocked"], (day, arm)
        # A binding reduction takes precedence over the frozen 1-lot deadband.
        skipped = (not blocked and old_contract == target and old_lots * desired > 0
                   and abs(desired - old_lots) == 1 and not (active and abs(desired) < abs(old_lots)))
        if blocked or skipped:
            held, lots = old_contract, old_lots
        else:
            held, lots = (target if desired else None), desired
        assert held == ref["held"] and (lots > 0) - (lots < 0) == (ref["lots"] > 0) - (ref["lots"] < 0)
        trades = {c: abs((lots if c == held else 0) - (old_lots if c == old_contract else 0))
                  for c in {old_contract, held} if c}
        gross = 0
        if old_lots:
            previous = quotes[signal_day, old_contract]["close"]
            price = bars[old_contract]["close" if blocked else "day_session_open"]
            gross += 5 * old_lots * (price - previous)
        if not blocked and lots:
            gross += 5 * lots * (bars[held]["close"] - bars[held]["day_session_open"])
        ledger.append(dict(ref, desired_lots=desired, skipped_one_lot=skipped, held=held, lots=lots,
                           gross=gross, traded_lots=sum(trades.values()),
                           traded_notional=sum(n * 5 * bars[c]["day_session_open"] for c, n in trades.items()),
                           exposure=abs(lots) * 5 * bars[held]["close"] if held else 0,
                           size_only_trade=bool(held and held == old_contract and old_lots * lots > 0
                                                and old_lots != lots),
                           term_gate=term, vrp_gate=vrp, gate_active=active, slope=f.get("slope"),
                           same_contract_rv=f.get("rv"), iv_minus_rv=f.get("vrp"),
                           variance_gap=f.get("variance_gap")))
        old_contract, old_lots = held, lots
    return ledger


def main():
    print("Started UTC:", datetime.now(timezone.utc).isoformat(), flush=True)
    selected, quotes, paths = pta.sources()
    paths += pta.panda_bars(quotes, set())
    days = [row["date"] for row in selected]
    risks, index = pta.r56.build_risk_inputs(selected, quotes)
    train = [f["hv"] / f["iv"] for d, f in risks.items() if "20231001" <= d <= "20231231" and f["iv"]]
    k = pta.median(train)
    controls = pta.r57.replay(selected, risks, quotes, index, k, "2025")
    for arm in CONTROLS:
        pta.r56.summarize(controls[arm], 1)
        path = PREVIOUS / "out" / f"daily_{arm}_s1.csv"
        old = pta.r56.read_csv(path)
        assert len(old) == len(controls[arm]) == 243
        for previous, current in zip(old, controls[arm]):
            assert all(("" if v is None else str(v)) == previous[key]
                       for key, v in current.items() if key in previous), (arm, current["date"])
        paths.append(path)
    chain, expiries, atm = load_chain(days, quotes)
    features = make_features(days, risks, atm, quotes)
    limits = evaluate_flags(features)
    futures = {**controls, **{arm: replay_futures(controls["IV_2LOT"], features, quotes, arm) for arm in GATES}}
    test = [day for day in days if day.startswith("2025")]
    feature_rows = []
    for day in test:
        f = features.get(day, {})
        near, far = f.get("near") or {}, f.get("far") or {}
        feature_rows.append(dict(date=day, known=risks[day]["iv_date"], near=near.get("contract"),
                                 far=far.get("contract"), near_dte=near.get("dte"), far_dte=far.get("dte"),
                                 near_iv=near.get("iv"), far_iv=far.get("iv"), rv=f.get("rv"),
                                 slope=f.get("slope"), vrp=f.get("vrp"), variance_gap=f.get("variance_gap"),
                                 term_gate=bool(f.get("term_gate")), vrp_gate=bool(f.get("vrp_gate"))))
    pta.r56.write_csv(OUT / "features.csv", feature_rows)
    schedules, events = build_schedules(days, test, atm, chain, features, ROOT)
    option_ledgers, fills, attempts = replay_options(days, test, chain, expiries, quotes, atm, limits, schedules)
    pta.r56.write_csv(OUT / "events.csv", events)
    pta.r56.write_csv(OUT / "option_fills.csv", fills)
    pta.r56.write_csv(OUT / "option_attempts.csv", attempts)
    metrics = dict(train_limits=limits, test_days=len(test),
                   coverage=dict(iv=sum(row["near"] is not None for row in feature_rows),
                                 term=sum(row["slope"] is not None for row in feature_rows),
                                 vrp=sum(row["vrp"] is not None for row in feature_rows),
                                 term_gate=sum(row["term_gate"] for row in feature_rows),
                                 vrp_gate=sum(row["vrp_gate"] for row in feature_rows)),
                   futures={}, options={})
    control = futures["IV_2LOT"]
    for arm, rows in futures.items():
        metrics["futures"][arm] = {tick: pta.r56.summarize(rows, tick) for tick in TICKS}
        metrics["futures"][arm]["changed_days"] = sum(a["lots"] != b["lots"] for a, b in zip(rows, control))
        metrics["futures"][arm]["gate_holding_days"] = sum(r.get("gate_active", False) and bool(r["lots"]) for r in rows)
        pta.r56.write_csv(OUT / f"daily_fut_{arm}.csv", rows)
    for arm, rows in option_ledgers.items():
        metrics["options"][arm] = {tick: summarize_options(rows, tick) for tick in TICKS}
        metrics["options"][arm]["planned_windows"] = len(schedules[arm])
        pta.r56.write_csv(OUT / f"daily_opt_{arm}.csv", rows)
    paths += [ROOT / f for f in ("run_backtest.py", "options.py", "verify.py", "TASK.md",
                                 "platform/INPUT.txt", "platform/INPUT_FINAL.txt", "raw/fomc_schedule_announced_20240809.html")]
    (ROOT / "INPUT_SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p}\n"
                                                 for p in sorted(set(paths))))
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print("Coverage", metrics["coverage"], "training", limits, flush=True)
    for kind in ("futures", "options"):
        for arm, results in metrics[kind].items():
            print(kind, arm, "net_pct 0/1/2/4", [round(results[t]["net_pct"], 5) for t in TICKS],
                  "MDD", round(results[1]["mdd_pct"], 5), "lots", results[1]["traded_lots"],
                  "turnover", round(results[1]["turnover_pct"], 5))
    print("PTA_ADVANCED_OK", f"{len(test)} days | {len(futures)} futures arms | {len(option_ledgers)} options arms",
          "| frozen 1458 rows reproduced", flush=True)


if __name__ == "__main__":
    main()
