"""Replay the frozen soybean oil / soybean meal study from local input snapshots."""

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys

import pandas as pd

from analysis_tables import block_ci, case_study, comparisons, performance, signal_diagnostics
from backtest import simulate
from charts import research_chart
from market import acquisition_audit, load_market
from verify import check_inputs, require


ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
SOURCE_NAMES = ("protocol.json", "研究协议.md", "run_research.py", "market.py", "backtest.py",
                "analysis_tables.py", "verify.py", "charts.py", "fetch_pandadata.py")


def timestamp():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def fingerprint(file):
    return sha256(file.read_bytes()).hexdigest()


def json_write(path, payload, mode="w"):
    with path.open(mode, encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def file_hashes():
    files = [ROOT / name for name in SOURCE_NAMES]
    files += sorted((ROOT / "data").glob("*.parquet"))
    files += [ROOT / "data" / name for name in ("pandadata_calls.jsonl", "catalog_source.json")]
    return {path.relative_to(ROOT).as_posix(): fingerprint(path) for path in files}


def execute(signals, books, cfg):
    buckets = {name: [] for name in ("trades", "daily", "fills", "decisions")}
    for phase, (start, end) in cfg["phases"].items():
        for strategy in ("B0", "B1", "output_control"):
            account = simulate(phase, strategy, signals.loc[start:end], books, cfg)
            for name, result in account.items():
                if len(result):
                    buckets[name].append(result)
    return {name: pd.concat(items, ignore_index=True) for name, items in buckets.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("preflight", "seal", "local", "quantstudio"))
    args = parser.parse_args()
    print(f"Interpreter {sys.executable}", flush=True)
    if sys.version_info[:2] != (3, 12) or Path(sys.executable).resolve() != Path(r"D:\Anaconda3\envs\quantworld\python.exe").resolve():
        raise SystemExit("Run with quantworld Python 3.12")
    cfg = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
    seal_path = ROOT / "frozen_inputs.json"
    if args.mode == "seal":
        json_write(seal_path, {"version": cfg["version"], "sealed_at": timestamp(), "files": file_hashes()}, mode="x")
        print(f"Frozen file list SHA256 {fingerprint(seal_path)}", flush=True)
        return
    if args.mode == "preflight":
        cfg["phases"].pop("holdout")
    else:
        seal = json.loads(seal_path.read_text(encoding="utf-8"))
        require(seal["files"] == file_hashes(), "Source or input snapshot differs from the frozen revision")
        folder = RESULTS / args.mode
        if folder.exists():
            raise FileExistsError(f"Existing run is preserved: {folder}")

    started_at = timestamp()
    signals, panels, books, qa = load_market(ROOT, cfg)
    tables = execute(signals, books, cfg)
    verified = check_inputs(ROOT, signals, tables, cfg)
    if args.mode == "preflight":
        print(json.dumps(verified), flush=True)
        return
    metrics, costs, annual = performance(tables, cfg)
    diagnostics = signal_diagnostics(signals, cfg)
    trades, changes, matched = comparisons(tables, signals, cfg)
    case, path = case_study(trades, panels)
    pnl = tables["daily"].groupby(["phase", "strategy"]).net.sum().unstack()
    require((changes.groupby("phase").net_difference_B1_minus_B0.sum().sort_index() - (pnl.B1 - pnl.B0)).abs().lt(1e-6).all(),
            "Decision changes do not reconcile to the account difference")
    verified["decision_attribution_reconciled"] = True
    output = {**tables, "trades": trades, "signals": signals.reset_index(), "metrics": metrics, "costs": costs,
              "annual": annual, "relation_diagnostics": diagnostics, "decision_changes": changes,
              "baseline_trades_by_margin": matched, "case_path": path, "fundamental_availability": acquisition_audit(ROOT)}

    RESULTS.mkdir(exist_ok=True)
    staging = RESULTS / f".{args.mode}-{os.getpid()}.part"
    staging.mkdir()
    for key, data in output.items():
        data.to_csv(staging / f"{key}.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    json_write(staging / "data_qa.json", qa)
    json_write(staging / "audit.json", verified)
    ci = block_ci(tables["daily"], cfg)
    json_write(staging / "oos_account_difference.json", ci)
    json_write(staging / "case.json", json.loads(case.to_json(date_format="iso")))
    research_chart(tables["daily"], case, path, staging / "样本外与失效案例.png", cfg)
    summary = {"study": cfg["version"], "mode": args.mode, "interpreter": sys.executable, "started_at": started_at,
               "completed_at": timestamp(), "input_manifest_sha256": fingerprint(seal_path),
               "versions": {package: version(package) for package in ("pandas", "numpy", "pyarrow", "statsmodels", "matplotlib")},
               "holdout": json.loads(metrics[metrics.phase.eq("holdout")].round(8).to_json(orient="records")),
               "audit": verified, "outputs": {file.name: fingerprint(file) for file in sorted(staging.iterdir())}}
    json_write(staging / "run.json", summary)
    staging.replace(folder)
    print(f"YM_RESEARCH_COMPLETE {args.mode} | {folder}", flush=True)
    print(json.dumps({"manifest_sha256": summary["input_manifest_sha256"],
                      "metrics_sha256": summary["outputs"]["metrics.csv"],
                      "holdout_net_cny": {row["strategy"]: row["net_cny"] for row in summary["holdout"]},
                      "fills_checked": verified["fills_checked"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
