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
ARMS = ("FIXED", "HV", "IV", "IV_HV")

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
    references = [BASELINE / "out" / f"daily_{arm}_s1.csv" for arm in ARMS]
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
            desired = direction * caps[arm]
            assert not direction or desired
            if blocked:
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
    controls = replay(selection, risks, quotes, index, k, "2024")
    for arm, rows in controls.items():
        summarize(rows, 1)
        prior = read_csv(BASELINE / "out" / f"daily_{arm}_s1.csv")
        assert len(rows) == len(prior) == 242
        for row, ref in zip(rows, prior):
            assert row["date"] == ref["date"] and (row["held"] or "") == ref["held"]
            for field in ("target_dir", "lots", "gross", "cost", "equity", "traded_lots", "traded_notional"):
                assert abs(row[field] - float(ref[field])) < 1e-6, (arm, field, row["date"])
    ledgers = replay(selection, risks, quotes, index, k, "2025")
    metrics = {}
    for arm, rows in ledgers.items():
        assert len(rows) == 243
        metrics[arm] = {ticks: summarize(rows, ticks) for ticks in SLIPPAGE}
        write_csv(OUT / f"daily_{arm}_s1.csv", rows)
    comparisons = {}
    for arm in ("IV", "IV_HV"):
        monthly = defaultdict(float)
        daily = []
        for a, b in zip(ledgers[arm], ledgers["HV"]):
            assert (a["lots"] > 0) - (a["lots"] < 0) == (b["lots"] > 0) - (b["lots"] < 0)
            if a["iv"] is None:
                assert a["desired_lots"] == b["desired_lots"]
            difference = a["net"] - b["net"]
            monthly[a["date"][:6]] += difference
            daily.append({
                "date": a["date"], "iv_date": a["iv_date"], "target_contract": a["target_contract"],
                "iv_underlying": a["iv_underlying"], "iv_used": a["iv"] is not None,
                "direction": a["target_dir"], "hv_lots": b["lots"], "variant_lots": a["lots"],
                "net_difference": difference, "gross_difference": a["gross"] - b["gross"],
                "cost_difference": a["cost"] - b["cost"],
            })
        assert sum(monthly.values()) == metrics[arm][1]["net_cny"] - metrics["HV"][1]["net_cny"]
        write_csv(OUT / f"{arm.lower()}_vs_hv_daily.csv", daily)
        comparisons[arm] = {
            "altered_lots_days": sum(row["hv_lots"] != row["variant_lots"] for row in daily),
            "increased_lots_days": sum(abs(row["hv_lots"]) < abs(row["variant_lots"]) for row in daily),
            "decreased_lots_days": sum(abs(row["hv_lots"]) > abs(row["variant_lots"]) for row in daily),
            "monthly_net": dict(monthly),
        }
    iv_rows = ledgers["IV"]
    summary = {
        "window": [iv_rows[0]["date"], iv_rows[-1]["date"]], "days": len(iv_rows),
        "blocked_dates": [row["date"] for row in iv_rows if row["blocked"]],
        "calibration_days": len(train), "calibration_matched": len(ratios), "iv_multiplier": k,
        "iv_matched_days": sum(row["iv"] is not None for row in iv_rows),
        "iv_matched_holding_days": sum(row["iv"] is not None and bool(row["lots"]) for row in iv_rows),
        "iv_fallback_holding_days": sum(row["iv"] is None and bool(row["lots"]) for row in iv_rows),
        "comparisons_vs_hv": comparisons,
        "metrics": metrics,
    }
    (OUT / "metrics.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("Validation OK: 968 prior daily rows reproduced; 243 test days, IV calendar/contract fallback and 16 cost scenarios.")
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
