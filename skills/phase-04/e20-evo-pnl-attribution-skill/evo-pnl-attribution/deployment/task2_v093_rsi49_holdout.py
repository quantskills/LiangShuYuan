"""Official EVO resource runner for one reviewed retrospective paired comparison."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import runpy
import sys
import traceback
import zipfile

PROJECT = Path("/home/coder/project/projects/proj_aa6bfc2c")
RUN = "task2_rsi49_retrospective_holdout_20261118_001"
PROTOCOL_SHA = "9c2f189989689c531fb88592bde2132810822f5972d4eef2fee8540a0079e589"
PAYLOAD_SHA = "0e9f6e9b4a794432a4cac34172e3809cf0bc57d2de9c624a07533a98dfa6c2ad"
SCANNER_SHA = "63cc84f0e49634817cdb26e9699519f323f83529928365c510238eeb4fb7efe9"
PAYLOAD_ARCHIVE = "task2_v093_rsi49_frozen_payload.zip"
REVIEW_NAME = "task2_v093_rsi49_scope_review.json"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    with path.open("x") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def prepare(project, job):
    blob = project / PAYLOAD_ARCHIVE
    scanner = project / "scan_prior_market_dates.py"
    if sha(blob) != PAYLOAD_SHA or sha(scanner) != SCANNER_SHA:
        raise ValueError("Frozen protocol package or known inventory tool changed")
    job.mkdir()
    payload = job / "payload"
    with zipfile.ZipFile(blob) as archive:
        if archive.testzip() or any(Path(n).is_absolute() or ".." in Path(n).parts for n in archive.namelist()):
            raise ValueError("Invalid frozen payload")
        archive.extractall(payload)
    if sha(payload / "protocol.json") != PROTOCOL_SHA:
        raise ValueError("Frozen protocol changed")
    period = read(payload / "protocol.json")["query"]
    date_from, date_to = period["start_date"], period["end_date"]
    raw = job / "platform_existing_dates.json"
    prior_args = sys.argv
    try:
        sys.argv = [str(scanner), "--root", str(project), "--out", str(raw)]
        runpy.run_path(str(scanner), run_name="__main__")
    finally:
        sys.argv = prior_args
    inventory = read(raw)
    overlap = {symbol: sum(date_from <= d.replace("-", "") <= date_to for d in dates["dates"])
               for symbol, dates in inventory["summary"].items()}
    report = {"comparison_id": RUN, "protocol_sha256": PROTOCOL_SHA, "payload_sha256": PAYLOAD_SHA,
              "inventory_sha256": sha(raw), "prior_price_date_counts": overlap,
              "counts": inventory["counts"], "earliest_known": min(x["min"] for x in inventory["summary"].values()),
              "latest_known": max(x["max"] for x in inventory["summary"].values()),
              "skipped_inventories": len(inventory["skipped"]), "limits": inventory["limits"],
              "review_relpath": REVIEW_NAME, "new_market_queries": 0, "new_formal_comparisons": 0}
    report["scope_pass"] = not any(overlap.values())
    save(job / "scope_preflight.json", report)
    return report


def run():
    job = PROJECT / "reports" / RUN
    scope_path = job / "scope_preflight.json"
    policy_path = job / "payload/protocol.json"
    review_path = PROJECT / REVIEW_NAME
    if not scope_path.exists():
        if review_path.exists():
            raise ValueError("Review file predates the inventory")
        report = prepare(PROJECT, job)
        print("FROZEN_RSI49_PREFLIGHT " + json.dumps(dict(report, scope_path=str(scope_path),
              scope_sha256=sha(scope_path)), ensure_ascii=False), flush=True)
        return
    scope = read(scope_path)
    if not review_path.exists():
        print("FROZEN_RSI49_PREFLIGHT " + json.dumps(dict(scope, scope_path=str(scope_path),
              scope_sha256=sha(scope_path)), ensure_ascii=False), flush=True)
        return

    if (not scope["scope_pass"] or scope["protocol_sha256"] != PROTOCOL_SHA or sha(policy_path) != PROTOCOL_SHA
            or sha(job / "platform_existing_dates.json") != scope["inventory_sha256"]):
        raise ValueError("Prior data exposure was not cleared")
    if read(review_path).get("scope_preflight_sha256") != sha(scope_path):
        raise ValueError("Independent review does not bind to this preflight")
    sys.path.insert(0, str(job / "payload/runtime"))
    from holdout_compare import execute, fetch, index, preflight

    record = {"comparison_id": RUN, "protocol_sha256": PROTOCOL_SHA, "scope_preflight_sha256": sha(scope_path),
              "review_sha256": sha(review_path)}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = job / f"execution_{stamp}.json"
    try:
        preflight(job, review_path)
        data = fetch(job, review_path)
        record["data_coverage"] = data["coverage"]
        record["data_receipt_sha256"] = sha(job / "data/receipt.json")
        print("FROZEN_RSI49_DATA " + json.dumps(record["data_coverage"], ensure_ascii=False), flush=True)
        comparison = execute(job, review_path)
        summary = read(job / "comparison/comparison.json")
        bundle = job / "formal_comparison_original.zip"
        if not bundle.exists():
            with zipfile.ZipFile(bundle, "x", zipfile.ZIP_DEFLATED) as archive:
                for folder in ("data", "comparison"):
                    for name in index(job / folder):
                        archive.write(job / folder / name, f"{folder}/{name}")
                for name in ("protocol.json", "manifest.json"):
                    archive.write(job / "payload" / name, f"frozen/{name}")
                archive.write(scope_path, "frozen/scope_preflight.json")
                archive.write(job / "platform_existing_dates.json", "frozen/platform_existing_dates.json")
                archive.write(review_path, "frozen/protocol_review.original.json")
        with zipfile.ZipFile(bundle) as archive:
            if archive.testzip():
                raise ValueError("Corrupted output archive")
        record.update(completed=True, completed_cells=comparison["completed_cells"],
                      resumed_without_replay=comparison["resumed_without_replay"], formal_holdout_run=True,
                      result=summary["mechanical_decision"], totals=summary["totals"],
                      gate_observations=summary["gate_observations"], contributions=summary["pnl_contributions"],
                      paired_exit_summary=summary["paired_exit_summary"], archive_sha256=sha(bundle),
                      archive=str(bundle.relative_to(PROJECT)), archive_bytes=bundle.stat().st_size)
    except Exception as exc:
        record.update(completed=False, error_type=type(exc).__name__, error=str(exc), traceback=traceback.format_exc(),
                      formal_comparison_started=(job / "comparison/authorization_usage.json").exists(),
                      data_requested=(job / "data/query_frozen.json").exists(),
                      raw_prices_present=(job / "data/market_raw.json").exists())
    save(output, record)
    print("FROZEN_RSI49_RESULT " + json.dumps(dict(record, execution_record=str(output.relative_to(PROJECT))),
                                               ensure_ascii=False), flush=True)


if __name__ == "__main__":
    run()
