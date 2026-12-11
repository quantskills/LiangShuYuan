"""Replay the PTA futures comparison using the pinned strategy and input files."""
import csv
from datetime import datetime
from hashlib import sha256
import gzip
import json
from math import isclose, isfinite
from pathlib import Path
from statistics import median
import sys
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "workflow/frozen/pta/pta-advanced-iv-oos-2026-20261112"
REFERENCE = ROOT / "results/reference"
sys.path.insert(0, str(FROZEN))
from data import TEST, append_2026, pta  # noqa: E402

ARMS = ("FIXED", "HV", "IV", "IV_HV", "HV_2LOT", "IV_2LOT")
TICKS = (0, 1, 2, 4)


def read_json(path):
    return json.loads(path.read_text())


def verify_official():
    manifest = read_json(FROZEN / "raw/official_manifest.json")
    assert len(manifest) == 396
    assert {(row["day"], row["kind"]) for row in manifest} == {
        (day, kind) for day in TEST for kind in ("Option", "Future")
    }
    for row in manifest:
        file = FROZEN / "raw/official" / f'{row["day"]}-{row["kind"]}.txt.gz'
        assert sha256(gzip.decompress(file.read_bytes())).hexdigest() == row["sha256"], file


def merge_2026(quotes):
    bars = {}
    for path in sorted((FROZEN / "raw/panda").glob("*.json")):
        payload = read_json(path)
        assert payload["ok"], path
        frame = payload["result"]
        rows = [dict(zip(frame["columns"], row)) for row in frame["rows"]] if isinstance(frame, dict) else frame
        for row in rows:
            key = str(row["date"]), row["symbol"]
            bar = {field: float(row[field]) for field in ("close", "day_session_open", "limit_up", "limit_down")}
            assert all(isfinite(value) for value in bar.values()), key
            assert key not in bars or bars[key] == bar, key
            bars[key] = bar
    for key, bar in bars.items():
        official = quotes[key]
        assert bar["close"] == official["close"], key
        if bar["day_session_open"] > 0:
            assert official["official_low"] <= bar["day_session_open"] <= official["official_high"], key
        official.update(bar)
    ranges = read_json(FROZEN / "platform/PANDA_REQUESTS.json")
    expected = {(day, row["symbol"]) for row in ranges for day in TEST
                if row["start_date"] <= day <= row["end_date"]}
    assert len(expected) == 255 and expected <= bars.keys(), sorted(expected - bars.keys())
    assert len(bars) == 259
    return bars


def lagged_risks(selection, risks, lag):
    """Change only the age of the IV input. T−1 futures/HV and frozen scale stay fixed."""
    updated = {}
    for i, row in enumerate(selection):
        day = row["date"]
        if day not in TEST:
            continue
        prior = selection[i - lag]
        risk = risks[day]
        assert prior["date"] < risk["signal_date"] < day
        iv = None
        try:
            call, put = float(prior["iv_call"]), float(prior["iv_put"])
            if prior["future"] == risk["target_contract"] and pta.r56.valid_price(call) and pta.r56.valid_price(put):
                iv = (call + put) / 200
        except (ValueError, TypeError):
            pass
        updated[day] = dict(risk, iv_date=prior["date"], iv_underlying=prior["future"],
                            iv_expiry=prior["expiry"], iv_both_traded=prior["both_traded"] == "True",
                            iv_call=prior["call"], iv_put=prior["put"], iv=iv)
    return updated


class SignalCalendar(list):
    """Present the audited source date to the frozen replay's T−2 guard only."""

    def __init__(self, selection, lag):
        super().__init__(selection)
        self.lag = lag

    def __getitem__(self, index):
        # The replay indexes the list only to validate IV input date.
        return super().__getitem__(index + 2 - self.lag)


def compare_metrics(actual, expected):
    assert actual.keys() == expected.keys()
    for key in actual:
        left, right = actual[key], expected[key]
        if isinstance(left, float):
            assert isclose(left, right, rel_tol=1e-12, abs_tol=1e-10), (key, left, right)
        else:
            assert left == right, (key, left, right)


def write_alignment(output, selection, rows, lag):
    sources = {row["date"]: row for row in selection}
    audit = []
    for row in rows:
        day, known = row["date"], row["iv_date"]
        source = sources[known]
        reason = ""
        if row["iv"] is None:
            reason = "different_underlying" if row["iv_underlying"] != row["target_contract"] else "invalid_iv"
        assert known < row["signal_date"] < day
        assert not row["iv"] or row["iv_underlying"] == row["target_contract"]
        assert source["call"] == row["iv_call"] and source["put"] == row["iv_put"]
        expiry = source["expiry"]
        remaining = (datetime.fromisoformat(expiry).date() - datetime.strptime(day, "%Y%m%d").date()).days
        if row["iv"] is not None:
            assert remaining > 0 and 15 <= int(source["days_to_exp"]) <= 60
        audit.append(dict(execution_day=day, execution_clock="09:00 Asia/Shanghai day-session proxy",
                          futures_signal_day=row["signal_date"], iv_day=known, lag=lag,
                          futures_contract=row["target_contract"], iv_underlying=row["iv_underlying"],
                          expiry=expiry, iv_source_dte=source["days_to_exp"],
                          call=row["iv_call"], put=row["iv_put"], call_iv_pct=source["iv_call"],
                          put_iv_pct=source["iv_put"], iv_both_traded=row["iv_both_traded"],
                          iv_used=row["iv"], hv=row["hv"], fallback=reason,
                          iv_held_lots=row["lots"], historical_version="unverified"))
    pta.r56.write_csv(output, audit)


def run_window(year, output, selection, risks, quotes, index, multiplier):
    expected = read_json(REFERENCE / year / "metrics.json")
    arms = pta.r57.replay(selection, risks, quotes, index, multiplier, year)
    assert list(arms) == list(ARMS)
    directory = output / year
    directory.mkdir()
    metrics = {}
    for arm, rows in arms.items():
        metrics[arm] = {str(tick): pta.r56.summarize(rows, tick) for tick in TICKS}
        path = directory / f"{arm}.csv"
        pta.r56.write_csv(path, rows)
        ref = REFERENCE / year / path.name
        if year == "2025":
            actual_rows = pta.r56.read_csv(path)
            previous_rows = pta.r56.read_csv(ref)
            assert len(actual_rows) == len(previous_rows) == 243
            for actual, previous in zip(actual_rows, previous_rows):
                assert {key: actual[key] for key in previous} == previous, (arm, actual["date"])
        else:
            assert path.read_bytes() == ref.read_bytes(), (year, arm)
        for tick in TICKS:
            key = str(tick)
            compare_metrics(metrics[arm][key], expected["metrics" if year == "2025" else "futures"][arm][key])
        s = metrics[arm]["1"]
        print(f'{year} {arm} | net {s["net_pct"]:+.4f}% | MDD {s["mdd_pct"]:.4f}% | '
              f'lots {s["traded_lots"]} | turnover {s["turnover_pct"]:.4f}%')
    write_alignment(directory / "alignment.csv", selection, arms["IV"], 2)
    (directory / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    return arms, metrics


def main():
    if sys.flags.optimize:
        raise SystemExit("Disable Python optimization so replay assertions run.")
    if len(sys.argv) > 2:
        raise SystemExit("Usage: python3 workflow/replay.py [new output directory]")
    output = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else Path(mkdtemp(prefix="pta-iv-replay-"))
    if len(sys.argv) == 2:
        output.mkdir(parents=True, exist_ok=False)
    print(f"Python {sys.version.split()[0]} | output {output}", flush=True)
    selection, quotes, _ = pta.sources()
    risks, index = pta.r56.build_risk_inputs(selection, quotes)
    ratios = [row["hv"] / row["iv"] for day, row in risks.items()
              if "20231001" <= day <= "20231231" and row["iv"] is not None]
    multiplier = median(ratios)
    assert len(ratios) == 57 and multiplier == 1.0001230079832348
    expected_2025 = pta.r56.read_csv(REFERENCE / "2025/selection.csv")
    assert [{k: str(v) for k, v in row.items()} for row in selection] == expected_2025
    needed = {(day, risk["target_contract"]) for day, risk in risks.items() if day.startswith("2025")}
    pta.panda_bars(quotes, needed)
    rows_25, _ = run_window("2025", output, selection, risks, quotes, index, multiplier)
    old_contract = ""
    for row in rows_25["FIXED"]:
        for contract in {old_contract, row["target_contract"]} - {"", None}:
            bar = quotes[row["date"], contract]
            assert bar["panda_close"] == bar["close"]
        old_contract = row["held"]

    verify_official()
    selected, _, _, _, _, expiries = append_2026(quotes)
    assert [r["date"] for r in selected] == TEST and len(TEST) == 198 and len(expiries) == 10
    expected_2026 = pta.r56.read_csv(REFERENCE / "2026/selection.csv")
    assert [{k: str(v) for k, v in row.items()} for row in selected] == expected_2026
    selection += selected
    risks, index = pta.r56.build_risk_inputs(selection, quotes)
    bars = merge_2026(quotes)
    for day in TEST:
        assert bars[day, risks[day]["target_contract"]]["day_session_open"] > 0
    rows_26, metrics = run_window("2026", output, selection, risks, quotes, index, multiplier)
    sensitivity = {"T-2": {arm: metrics[arm] for arm in ARMS[:4]}}
    for lag in (3, 5):
        tag = f"T-{lag}"
        older = lagged_risks(selection, risks, lag)
        arms = pta.r57.replay(SignalCalendar(selection, lag), older, quotes, index, multiplier, "2026")
        sensitivity[tag] = {}
        for arm in ARMS[:4]:
            sensitivity[tag][arm] = {str(tick): pta.r56.summarize(arms[arm], tick) for tick in TICKS}
            if arm in ("FIXED", "HV"):
                assert sensitivity[tag][arm] == sensitivity["T-2"][arm]
            else:
                pta.r56.write_csv(output / f"{tag}_{arm}.csv", arms[arm])
        write_alignment(output / f"{tag}_alignment.csv", selection, arms["IV"], lag)
        print(f'{tag} | IV aligned {sum(row["iv"] is not None for row in arms["IV"])} / {len(TEST)} | '
              f'IV net {sensitivity[tag]["IV"]["1"]["net_pct"]:+.4f}% | '
              f'HV+IV net {sensitivity[tag]["IV_HV"]["1"]["net_pct"]:+.4f}%')
    (output / "lag-sensitivity.json").write_text(json.dumps(sensitivity, indent=2) + "\n")
    assert len(rows_26["IV"]) == 198
    print("PTA_PORTABLE_REPLAY_OK | 2646 daily rows | 48 frozen cost scenarios | T-3/T-5 diagnostics")


if __name__ == "__main__":
    main()
