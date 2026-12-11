import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median, stdev

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent / "ma-iv-2024-backtest-20261111"
BASELINE = ROOT.parent / "ma-trend-filter-iv-hv-20261111"
COVERAGE = ROOT.parent / "ma-iv-2025-coverage-20261110"
REFILLS = ROOT.parent / "ma-iv-sizing-exploratory-20261111"
SELECTION = DATA / "independent/exchange_selection.csv"
SELECTION_2025 = COVERAGE / "analysis/coverage_daily.csv"
CALENDAR = COVERAGE / "raw/trade_cal_SH_2025_response.json"
SIGNAL_SOURCE = ROOT.parent / "ma-trend-filter-baseline-20261111" / "run_trend.py"
OUT = ROOT / "out"
INITIAL = 1_000_000
MULTIPLIER = 10
SLIPPAGE = (0, 1, 2, 4)
CONTROLS = ("FIXED", "HV", "IV", "IV_HV")
THRESHOLD_ARMS = {"HV_2LOT": "HV", "IV_2LOT": "IV"}
ARMS = (*CONTROLS, *THRESHOLD_ARMS)
REFERENCES = {
    "2024": BASELINE / "out",
    "2025": ROOT.parent / "ma-trend-filter-iv-hv-2025-20261111" / "out",
}

def read_csv(path):
    with path.open() as file:
        return list(csv.DictReader(file))

def write_csv(path, rows):
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

def valid_price(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0

def snapshot_inputs():
    futures = sorted((DATA / "raw").glob("future_daily_*_response.json"))
    futures += sorted((COVERAGE / "raw").glob("future_daily_*_response.json"))
    futures += sorted((REFILLS / "raw").glob("refill_*_response.json"))
    references = [directory / f"daily_{arm}_s1.csv" for directory in REFERENCES.values() for arm in CONTROLS]
    paths = [ROOT / "TASK.md", Path(__file__), SIGNAL_SOURCE, SELECTION, SELECTION_2025,
             CALENDAR, *references, *futures]
    (ROOT / "INPUT_SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path}\n" for path in paths
    ))
    quotes = {}
    for path in futures:
        payload = json.loads(path.read_text())
        assert payload["ok"], path
        frame = payload["result"]
        for values in frame["rows"]:
            row = dict(zip(frame["columns"], values))
            key = row["date"], row["symbol"]
            row = {field: row[field] for field in ("close", "day_session_open", "limit_up", "limit_down")}
            assert key not in quotes or row == quotes[key], key
            quotes[key] = row
    year = read_csv(SELECTION_2025)
    calendar = json.loads(CALENDAR.read_text())
    assert calendar["ok"]
    dates = [str(row["nature_date"]) for row in calendar["result"] if row["is_trade"]]
    assert dates == [row["date"] for row in year] and len(dates) == 243
    # Coverage also checks option-leg trading activity. IV validity is separate.
    assert all(row["coverage_ok"] == "True" or row["note"] == "LEG_NOT_TRADED" for row in year)
    return read_csv(SELECTION) + year, quotes

def build_risk_inputs(selection, quotes):
    returns = {}
    risks = {}
    index = {}
    for i, row in enumerate(selection[1:], 1):
        prior = selection[i - 1]
        a = quotes[prior["date"], prior["future"]]["close"]
        b = quotes[row["date"], prior["future"]]["close"]
        assert a == float(prior["future_close"]) and valid_price(b)
        returns[i] = math.log(b / a)
        index[i] = 100.0 if i == 1 else index[i - 1] * math.exp(returns[i])
        if i < 21:
            continue
        iv_row = selection[i - 2]
        iv = None
        try:
            call, put = float(iv_row["iv_call"]), float(iv_row["iv_put"])
            if iv_row["future"] == prior["future"] and valid_price(call) and valid_price(put):
                iv = (call + put) / 200
        except (ValueError, TypeError):
            pass
        risks[row["date"]] = {
            "signal_date": prior["date"],
            "target_contract": prior["future"],
            "target_previous_close": a,
            "iv_date": iv_row["date"],
            "iv_underlying": iv_row["future"],
            "iv_expiry": iv_row["expiry"],
            "iv_both_traded": iv_row["both_traded"] == "True",
            "iv_call": iv_row["call"],
            "iv_put": iv_row["put"],
            "iv": iv,
            "hv": stdev(returns[j] for j in range(i - 20, i)) * math.sqrt(252),
        }
    return risks, index

def desired_lots(volatility, signal_close):
    return min(30, math.floor(50_000 / max(.05, volatility) / (MULTIPLIER * signal_close)))

def quote(quotes, date, contract):
    bar = quotes[date, contract]
    assert all(valid_price(bar[key]) for key in ("day_session_open", "close", "limit_up", "limit_down"))
    return bar

def direction_signal(held, index, signal_index):
    current = index[signal_index]
    channel = [index[j] for j in range(signal_index - 20, signal_index)]
    exit_channel = channel[-10:]
    moving_average = sum(index[j] for j in range(signal_index - 59, signal_index + 1)) / 60
    candidate = 1 if current > max(channel) else -1 if current < min(channel) else 0
    trend = (current > moving_average) - (current < moving_average)
    entry = candidate if candidate == trend else 0
    if held > 0:
        return 1 if current >= min(exit_channel) else min(0, entry)
    if held < 0:
        return -1 if current <= max(exit_channel) else max(0, entry)
    return entry

def replay(selection, risks, quotes, index, k, year):
    books = {arm: (None, 0) for arm in ARMS}
    ledgers = {arm: [] for arm in ARMS}
    held_direction = 0
    for i, selected in enumerate(selection):
        date = selected["date"]
        if not date.startswith(year):
            continue
        risk = risks[date]
        signal_day = risk["signal_date"]
        target = risk["target_contract"]
        assert risk["iv_date"] == selection[i - 2]["date"] < signal_day < date
        direction = direction_signal(held_direction, index, i - 1)
        hv, iv = risk["hv"], risk["iv"]
        iv_vol = k * iv if iv is not None else hv
        blend = math.hypot(hv, iv_vol) / math.sqrt(2) if iv is not None else hv
        caps = {
            "FIXED": 10,
            "HV": desired_lots(hv, risk["target_previous_close"]),
            "IV": desired_lots(iv_vol, risk["target_previous_close"]),
            "IV_HV": desired_lots(blend, risk["target_previous_close"]),
        }
        contracts = {target} | {contract for contract, lots in books.values() if lots}
        bars = {contract: quote(quotes, date, contract) for contract in contracts}
        blocked = any(not bar["limit_down"] < bar["day_session_open"] < bar["limit_up"]
                      for bar in bars.values())
        for arm, (old_contract, old_lots) in books.items():
            desired = direction * caps[THRESHOLD_ARMS.get(arm, arm)]
            assert not direction or desired
            skipped = bool(
                arm in THRESHOLD_ARMS and not blocked and old_contract == target
                and old_lots * desired > 0 and abs(desired - old_lots) == 1
            )
            if blocked or skipped:
                held, lots = old_contract, old_lots
            else:
                held, lots = (target if desired else None), desired
            trades = {c: abs((lots if c == held else 0) - (old_lots if c == old_contract else 0))
                      for c in {old_contract, held} if c}
            gross = 0
            if blocked and old_lots:
                previous = quotes[signal_day, old_contract]["close"]
                gross = MULTIPLIER * old_lots * (bars[old_contract]["close"] - previous)
            elif not blocked:
                if old_lots:
                    previous = quotes[signal_day, old_contract]["close"]
                    gross += MULTIPLIER * old_lots * (bars[old_contract]["day_session_open"] - previous)
                if lots:
                    gross += MULTIPLIER * lots * (bars[held]["close"] - bars[held]["day_session_open"])
            ledgers[arm].append({
                "date": date, **risk, "iv_vol_with_fallback": iv_vol, "blend_vol": blend,
                "target_dir": direction, "desired_lots": desired, "blocked": blocked,
                "skipped_one_lot": skipped,
                "held": held, "lots": lots, "gross": gross, "traded_lots": sum(trades.values()),
                "traded_notional": sum(n * MULTIPLIER * bars[c]["day_session_open"] for c, n in trades.items()),
                "exposure": abs(lots) * MULTIPLIER * bars[held]["close"] if held else 0,
                "roll": bool(old_contract and held and old_contract != held),
                "size_only_trade": bool(held and held == old_contract and old_lots * lots > 0 and old_lots != lots),
            })
            books[arm] = held, lots
        if not blocked:
            held_direction = direction
    return ledgers

def summarize(rows, ticks):
    equity = peak = INITIAL
    drawdown = 0
    cost_per_lot = 2 + 10 * ticks
    for row in rows:
        cost = cost_per_lot * row["traded_lots"]
        equity += row["gross"] - cost
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
        if ticks == 1:
            row.update(cost=cost, net=row["gross"] - cost, equity=equity)
    lots = sum(row["traded_lots"] for row in rows)
    gross = sum(row["gross"] for row in rows)
    assert abs(equity - INITIAL - gross + lots * cost_per_lot) < 1e-6
    return {
        "net_cny": equity - INITIAL, "net_pct": (equity - INITIAL) / INITIAL * 100,
        "mdd_pct": drawdown * 100, "gross_cny": gross, "cost_cny": lots * cost_per_lot,
        "traded_lots": lots, "trade_days": sum(row["traded_lots"] > 0 for row in rows),
        "turnover_pct": sum(row["traded_notional"] for row in rows) / INITIAL * 100,
        "avg_notional": mean(row["exposure"] for row in rows),
        "avg_abs_lots_when_held": mean(abs(row["lots"]) for row in rows if row["lots"]),
        "holding_days": sum(bool(row["lots"]) for row in rows),
        "roll_days": sum(row["roll"] for row in rows),
        "size_only_trade_days": sum(row["size_only_trade"] for row in rows),
        "terminal_lots": rows[-1]["lots"],
    }

def main():
    print("Started UTC:", datetime.now(timezone.utc).isoformat(), flush=True)
    selection, quotes = snapshot_inputs()
    risks, index = build_risk_inputs(selection, quotes)
    train = [row for date, row in risks.items() if "20231001" <= date <= "20231231"]
    ratios = [row["hv"] / row["iv"] for row in train if row["iv"] is not None]
    k = median(ratios)
    assert len(train) == 60 and len(ratios) == 57
    assert math.isclose(k, .9690690452019043, rel_tol=1e-12)
    summary = {}
    for year, expected_days in (("2024", 242), ("2025", 243)):
        ledgers = replay(selection, risks, quotes, index, k, year)
        metrics = {}
        for arm, rows in ledgers.items():
            assert len(rows) == expected_days
            metrics[arm] = {ticks: summarize(rows, ticks) for ticks in SLIPPAGE}
            write_csv(OUT / f"daily_{year}_{arm}_s1.csv", rows)
            if arm in CONTROLS:
                previous = read_csv(REFERENCES[year] / f"daily_{arm}_s1.csv")
                assert len(previous) == expected_days
                for row, ref in zip(rows, previous):
                    assert row["date"] == ref["date"] and (row["held"] or "") == ref["held"]
                    for field in ("target_dir", "lots", "gross", "cost", "equity", "traded_lots", "traded_notional"):
                        assert abs(row[field] - float(ref[field])) < 1e-6, (year, arm, field, row["date"])
            main_case = metrics[arm][1]
            main_case["skipped_one_lot_days"] = sum(row["skipped_one_lot"] for row in rows)
            main_case["resize_lots"] = sum(row["traded_lots"] for row in rows if row["size_only_trade"])
        summary[year] = {"days": expected_days, "metrics": metrics}
    (OUT / "metrics.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("Validation OK: 1,940 prior ledger rows reproduced. 48 year, strategy and cost scenarios.")
    for year, results in summary.items():
        print(year)
        for arm, costs in results["metrics"].items():
            row = costs[1]
            print(arm, "net", row["net_cny"], "MDD", round(row["mdd_pct"], 4),
                  "lots", row["traded_lots"], "turnover_pct", round(row["turnover_pct"], 2))

if __name__ == "__main__":
    main()
