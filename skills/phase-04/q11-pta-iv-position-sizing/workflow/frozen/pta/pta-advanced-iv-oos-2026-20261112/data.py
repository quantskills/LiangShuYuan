from collections import defaultdict
from datetime import date
import importlib.util
import json
from pathlib import Path
import sys

from fetch import calendar, START, END

ROOT = Path(__file__).resolve().parent
ADVANCED = ROOT.parent / "pta-advanced-iv-2025-20261112"
sys.path.insert(0, str(ADVANCED))
SPEC = importlib.util.spec_from_file_location("pta_advanced_frozen", ADVANCED / "run_backtest.py")
advanced = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(advanced)
pta = advanced.pta
TEST = [d for d in calendar() if START <= d <= END]
CUTOFF = "20261030"


def calendar_months():
    days = defaultdict(list)
    for day in calendar():
        days[int(day[:6])].append(day)
    # Under the 15th-of-month rule these are the last three normal weekdays
    # before the January cutoff. TA2702 is eligible only if the listed legs trade.
    days[202701] = ["20270113", "20270114", "20270115"]
    days[202512] = sorted(p.name[:8] for p in pta.root.joinpath("raw").glob("202512*-Future.txt.gz"))
    return days


def raw_paths(day):
    base = ROOT / "raw/official" if day.startswith("2026") else pta.root / "raw"
    return (base / f"{day}-{kind}.txt.gz" for kind in ("Option", "Future"))


def append_2026(quotes):
    expiry = {}
    observed = {}
    month_days = calendar_months()
    selection, chain, atm, paths = [], {}, {}, []
    date_objects = {day: date.fromisoformat(pta.iso(day)) for days in month_days.values() for day in days}
    for day in month_days[202512][-2:] + TEST:
        opt_path, fut_path = raw_paths(day)
        paths += [opt_path, fut_path]
        for code, row in pta.parse(fut_path, pta.future_pattern).items():
            full = pta.standard(day, code)
            quotes[day, full] = dict(close=float(row["今收盘"]), volume=int(row["成交量(手)"]),
                                     official_low=float(row["最低价"]), official_high=float(row["最高价"]),
                                     official_settle=float(row["今结算"]))
        options = pta.parse(opt_path, pta.option_pattern)
        pairs = defaultdict(list)
        for code, row in options.items():
            base, side, strike = pta.option_pattern.fullmatch(code).groups()
            full = pta.standard(day, base)
            month = 200000 + int(full[2:6])
            y, m = divmod(month, 100)
            previous = (y if m > 1 else y - 1) * 100 + (m - 1 if m > 1 else 12)
            if previous not in month_days or (day, full) not in quotes:
                continue
            if full not in expiry:
                expiry[full] = pta.expiry_for(month, month_days)
            observed[full] = day
            key = (full, side, int(strike))
            raw_iv = row["隐含波动率"]
            chain[day, key] = dict(close=float(row["今收盘"]), settle=float(row["今结算"]),
                                   volume=int(row["成交量(手)"]), iv=float(raw_iv) / 100 if raw_iv else 0)
            if side == "C" and f"{base}P{strike}" in options:
                pairs[full].append(int(strike))
        for full, strikes in pairs.items():
            dte = (date_objects[expiry[full]] - date_objects[day]).days
            close = quotes[day, full]["close"]
            assert close > 0
            strike = min(strikes, key=lambda k: (abs(k - close), k))
            pair = tuple((full, side, strike) for side in "CP")
            call, put = [chain[day, leg] for leg in pair]
            atm[day, full] = dict(contract=full, pair=pair, dte=dte,
                                  iv=(call["iv"] + put["iv"]) / 2,
                                  traded=all(r["iv"] > 0 and r["volume"] > 0 for r in (call, put)))
        if day not in TEST:
            continue
        eligible = (atm[day, contract] for contract in pairs if 15 <= atm[day, contract]["dte"] <= 60)
        near = min(eligible, key=lambda a: (abs(a["dte"] - 30), expiry[a["contract"]], a["contract"]))
        full, dte, pair = (near[k] for k in ("contract", "dte", "pair"))
        short = f"TA{full[3:6]}"
        strike = pair[0][2]
        call, put = (f"{short}{side}{strike}" for side in "CP")
        selection.append(dict(date=day, future=full, expiry=pta.iso(expiry[full]), days_to_exp=dte,
                              future_close=quotes[day, full]["close"], strike=strike, call=call+".CZC", put=put+".CZC",
                              iv_call=options[call]["隐含波动率"], iv_put=options[put]["隐含波动率"],
                              both_traded=str(all(chain[day, leg]["volume"] > 0 for leg in pair))))
    # Check all option months that actually expire within the evaluation archive.
    reconciled = {full: last for full, last in observed.items() if expiry[full] <= CUTOFF}
    assert reconciled and all(expiry[full] == last for full, last in reconciled.items()), reconciled
    return selection, chain, expiry, atm, paths, reconciled


def requests(selection, previous):
    slots = defaultdict(list)
    for i, row in enumerate([previous] + selection[:-1]):
        slots[row["future"]].append(i)
    return [dict(symbol=contract, start_date=TEST[max(0, min(indices) - 1)],
                 end_date=TEST[min(len(TEST) - 1, max(indices) + 5)])
            for contract, indices in sorted(slots.items())]


if __name__ == "__main__":
    selection, _, _, _, _, reconciled = append_2026({})
    prev = pta.r56.read_csv(pta.root / "out/selection.csv")[-1]
    queries = requests(selection, prev)
    (ROOT / "platform/PANDA_REQUESTS.json").write_text(json.dumps(queries, indent=2)+"\n")
    print("PandaData required ranges", [(q["symbol"], q["start_date"], q["end_date"]) for q in queries])
    print("Official expiry matches", reconciled)
