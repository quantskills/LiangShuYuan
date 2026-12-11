import csv
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import re
from statistics import median
import sys

root = Path(__file__).resolve().parent
ma = root.parents[1] / "ma"
prior_source = ma / "ma-trend-filter-iv-hv-2025-20261111/run_backtest.py"
threshold_source = ma / "ma-trend-two-lot-threshold-20261111/run_backtest.py"
historical = ma / "ma-iv-2024-backtest-20261111/independent/czce"
calendar = ma / "ma-iv-2025-coverage-20261110/raw/trade_cal_SH_2025_response.json"
spec = importlib.util.spec_from_file_location("frozen_r56", prior_source)
r56 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r56)
threshold_spec = importlib.util.spec_from_file_location("frozen_r57", threshold_source)
r57 = importlib.util.module_from_spec(threshold_spec)
threshold_spec.loader.exec_module(r57)
r57.MULTIPLIER = 5
r56.MULTIPLIER = 5  # PTA: 5 t/lot * 2 CNY/t per tick = 10 CNY/lot per tick.
option_pattern = re.compile(r"(TA\d{3})([CP])(\d+)")
future_pattern = re.compile(r"TA\d{3}")

def parse(path, pattern):
    lines = gzip.decompress(path.read_bytes()).decode("utf-8-sig").splitlines()
    header = [part.strip() for part in lines[1].split("|")]
    rows = {}
    for line in lines[2:]:
        parts = [part.strip().replace(",", "") for part in line.split("|")]
        if pattern.fullmatch(parts[0]):
            assert len(parts) == len(header) and parts[0] not in rows, (path, parts[0])
            rows[parts[0]] = dict(zip(header, parts))
    return rows

def iso(day):
    return f"{day[:4]}-{day[4:6]}-{day[6:]}"

def standard(day, code):
    decade = int(day[:3]) * 10
    year = decade + int(code[2])
    if year < int(day[:4]) - 1:
        year += 10
    return f"TA{year%100:02d}{code[3:5]}.CZC"

def expiry_for(month, month_days):
    year, mm = divmod(month, 100)
    prev = (year if mm > 1 else year - 1) * 100 + (mm - 1 if mm > 1 else 12)
    sessions = month_days[prev]
    if month < 202401:
        return sessions[2]
    return [day for day in sessions if day[-2:] <= "15"][-3]

def sources():
    old_days = sorted(path.name[:8] for path in historical.glob("*-Option.txt.gz"))
    new_days = [str(row["nature_date"]) for row in json.loads(calendar.read_text())["result"] if row["is_trade"]]
    assert len(new_days) == 243 and old_days[-1] == "20241231"
    all_days = old_days + new_days
    month_days = defaultdict(list)
    for day in all_days:
        month_days[int(day[:6])].append(day)
    # Published exchange calendar through the two future expiry windows used by the DTE filter.
    month_days[202601] = ["202601"+str(d).zfill(2) for d in (5,6,7,8,9,12,13,14,15)]
    month_days[202602] = ["202602"+str(d).zfill(2) for d in (2,3,4,5,6,9,10,11,12,13)]
    expires = {}
    observed_last = {}
    selected = []
    quotes = {}
    paths = [Path(__file__), root/"TASK.md", prior_source, threshold_source, calendar, root/"raw/official_manifest.json"]
    for day in all_days:
        base = historical if day in old_days else root/"raw"
        opt_path, fut_path = (base/f"{day}-{kind}.txt.gz" for kind in ("Option", "Future"))
        paths.extend((opt_path, fut_path))
        opt = parse(opt_path, option_pattern)
        fut = parse(fut_path, future_pattern)
        for code, row in fut.items():
            quotes[day, standard(day, code)] = {"close": float(row["今收盘"]),
                                                  "volume": int(row["成交量(手)"])}
        candidates = defaultdict(list)
        for key in opt:
            code, side, strike = option_pattern.fullmatch(key).groups()
            full = standard(day, code)
            observed_last[full] = day
            if side != "C" or f"{code}P{strike}" not in opt:
                continue
            month = 200000 + int(full[2:6])
            year, mm = divmod(month, 100)
            prev = (year if mm > 1 else year - 1) * 100 + (mm - 1 if mm > 1 else 12)
            if prev not in month_days:
                assert prev < 202308 or (prev > 202602 and day <= "20251231")
                continue
            expiry = expires.setdefault(full, expiry_for(month, month_days))
            dte = (date.fromisoformat(iso(expiry)) - date.fromisoformat(iso(day))).days
            if 15 <= dte <= 60:
                candidates[abs(dte-30), expiry, full, dte, code].append(int(strike))
        key = min(candidates)
        _, expiry, full, dte, code = key
        close = quotes[day, full]["close"]
        assert close > 0, (day, full)
        strike = min(candidates[key], key=lambda value: (abs(value-close), value))
        call, put = (f"{code}{side}{strike}" for side in "CP")
        selected.append(dict(date=day, future=full, expiry=iso(expiry), days_to_exp=dte,
                             future_close=close, strike=strike, call=call+".CZC", put=put+".CZC",
                             iv_call=opt[call]["隐含波动率"], iv_put=opt[put]["隐含波动率"],
                             both_traded=str(all(int(opt[k]["成交量(手)"]) > 0 for k in (call, put)))))
    # Reconcile scheduled expiry against last appearance for selected series that expired in archive.
    for day in month_days[202601] + ["20260211", "20260212"]:
        path = root/"raw"/f"{day}-Option.txt.gz"
        paths.append(path)
        for key in parse(path, option_pattern):
            observed_last[standard(day, key[:5])] = day
    for full in {row["future"] for row in selected}:
        expiry = expires[full]
        if expiry <= "20260211":
            assert observed_last[full] == expiry, (full, observed_last[full], expiry)
    return selected, quotes, paths

def panda_bars(quotes, needed):
    paths = sorted((root/"raw").glob("future_daily_TA*_response.json"))
    data = {}
    for path in paths:
        payload = json.loads(path.read_text())
        if not payload.get("ok"):
            continue
        result = payload["result"]
        rows = [dict(zip(result["columns"], row)) for row in result["rows"]] if isinstance(result, dict) else result
        for row in rows:
            key = str(row["date"]), row["symbol"]
            if key not in quotes:
                continue
            if key in needed:
                assert float(row["close"]) == quotes[key]["close"], (key, row["close"], quotes[key]["close"])
            fields = {field: row[field] for field in ("day_session_open", "limit_up", "limit_down")}
            fields["panda_close"] = row["close"]
            assert key not in data or data[key] == fields, key
            data[key] = fields
    missing = needed - data.keys()
    assert not missing, sorted(missing)
    for key, bar in data.items():
        quotes[key].update(bar)
    return paths

def main():
    print("Started UTC:", datetime.now(timezone.utc).isoformat(), flush=True)
    selected, quotes, paths = sources()
    r56.write_csv(root/"out/selection.csv", selected)
    risks, index = r56.build_risk_inputs(selected, quotes)
    train = [risk for day, risk in risks.items() if "20231001" <= day <= "20231231"]
    ratios = [r["hv"]/r["iv"] for r in train if r["iv"] is not None]
    assert len(train) == 60 and len(ratios) >= 45
    k = median(ratios)
    test = [row for row in selected if row["date"].startswith("2025")]
    needed = {(row["date"], risks[row["date"]]["target_contract"]) for row in test}
    contracts = Counter(contract for day, contract in needed)
    print("Official selection verified:", len(selected), "days; 2025 sessions:", len(test),
          "; target counts:", dict(sorted(contracts.items())), "; calibration:", len(ratios), k, flush=True)
    if "--selection-only" in sys.argv:
        return
    paths += panda_bars(quotes, needed)
    (root/"INPUT_SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path}\n" for path in paths))
    ledgers = r56.replay(selected, risks, quotes, index, k, "2025")
    executed = set(needed)
    previous_contract = None
    for row in ledgers["FIXED"]:
        if previous_contract:
            executed.add((row["date"], previous_contract))
        previous_contract = row["held"]
    for key in executed:
        assert quotes[key]["panda_close"] == quotes[key]["close"], key
    threshold_ledgers = r57.replay(selected, risks, quotes, index, k, "2025")
    for arm, rows in ledgers.items():
        assert [{k: v for k, v in row.items() if k != "skipped_one_lot"}
                for row in threshold_ledgers[arm]] == rows, arm
    ledgers.update({arm: threshold_ledgers[arm] for arm in r57.THRESHOLD_ARMS})
    metrics = {}
    for arm, rows in ledgers.items():
        assert len(rows) == 243
        metrics[arm] = {ticks: r56.summarize(rows, ticks) for ticks in r56.SLIPPAGE}
        r56.write_csv(root/"out"/f"daily_{arm}_s1.csv", rows)
    iv = ledgers["IV"]
    hv = ledgers["HV"]
    for a,b in zip(iv,hv):
        assert (a["lots"] > 0) - (a["lots"] < 0) == (b["lots"] > 0) - (b["lots"] < 0)
        assert a["iv_date"] < a["signal_date"] < a["date"]
        assert a["iv"] is None or a["iv_underlying"] == a["target_contract"]
        assert a["iv"] is not None or a["desired_lots"] == b["desired_lots"]
    summary = dict(window=[test[0]["date"],test[-1]["date"]], days=len(test), calibration_days=len(train),
                   calibration_matched=len(ratios), iv_multiplier=k, execution_target_counts=dict(sorted(contracts.items())),
                   matched_futures_bars=len(executed),
                   selected_valid_iv_days=sum(all(float(row[k]) > 0 for k in ("iv_call","iv_put")) for row in test),
                   selected_both_traded_days=sum(row["both_traded"]=="True" for row in test),
                   iv_matched_days=sum(r["iv"] is not None for r in iv),
                   iv_matched_holding_days=sum(r["iv"] is not None and bool(r["lots"]) for r in iv),
                   iv_matched_both_traded_days=sum(r["iv"] is not None and r["iv_both_traded"] for r in iv),
                   iv_fallback_holding_days=sum(r["iv"] is None and bool(r["lots"]) for r in iv),
                   blocked_dates=[r["date"] for r in iv if r["blocked"]],
                   thin_futures_days=sum(quotes[key]["volume"] < 1000 for key in needed),
                   sizing_days_vs_hv=sum(a["lots"] != b["lots"] for a,b in zip(iv,hv)),
                   metrics=metrics)
    (root/"out/metrics.json").write_text(json.dumps(summary,indent=2)+"\n")
    print(json.dumps({k:v for k,v in summary.items() if k != "metrics"}, ensure_ascii=False))
    for arm, group in metrics.items():
        print(arm, "1 tick:", group[1], "net pct by ticks:", {ticks:r["net_pct"] for ticks,r in group.items()})
    print("PTA_BACKTEST_OK | 243 days | 6 arms | 24 cost scenarios", flush=True)

if __name__ == "__main__":
    main()
