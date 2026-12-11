#!/usr/bin/env python3
"""Prepare and verify a research run started by the QuantStudio host CLI."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import yaml

ROOT = Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "scripts" / "quantstudio_research.mjs"
RESEARCH_ARTIFACTS = {
    "baseline_lock.json", "comparison_lock.json", "training_manifest.json", "metrics.csv",
    "equity_curve.csv", "trades.csv", "matching_audit.csv", "ledger_reconciliation.json",
    "robustness_report.md", "data_audit.md", "conclusion.md", "io_index.json",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def record(path):
    return {
        "path": str(path), "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def prepare(args):
    config = args.config.resolve(strict=True)
    output = args.out.resolve()
    cfg = yaml.safe_load(config.read_text(encoding="utf-8"))
    if cfg["research"]["mode"] != "real" or cfg["research"].get("allow_test_fixture"):
        raise ValueError("QuantStudio research requires real mode without test fixtures")
    if args.diagnostic and not args.scope:
        raise ValueError("Diagnostic execution requires a previously written --scope")
    strategy = cfg["strategy"]
    signals = (args.input_root.resolve() / strategy["frozen_signals_path"]).resolve()
    strategy["frozen_signals_path"] = str(signals)
    inputs = [config, signals, *(signals.parent / name for name in ("bars.csv", "contract.json", "meta.json"))]
    if strategy.get("exit_rules_path"):
        rules = (args.input_root.resolve() / strategy["exit_rules_path"]).resolve()
        strategy["exit_rules_path"] = str(rules)
        inputs.append(rules)
    scope = args.scope.resolve(strict=True) if args.scope else None
    scope_record = record(scope) if scope else None
    inputs.extend(path.resolve(strict=True) for path in args.evidence)
    prepared_inputs = [record(path) for path in dict.fromkeys(inputs)]
    if read_json(signals.parent / "meta.json").get("label", "").upper() in {"TEST_FIXTURE", "SYNTHETIC_DEMO"}:
        raise ValueError("Input data is labeled as a test fixture")
    cfg["outputs"]["directory"] = str(output / "research")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    staged = output / "research-config.yaml"
    staged.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    request = {
        "schema": 1, "session_id": str(uuid4()), "prepared_at_utc": now(),
        "mode": "diagnostic" if args.diagnostic else "strict", "symbol": cfg["market"]["symbol"],
        "directory": str(output), "skill_root": str(ROOT), "config": str(staged),
        "python": sys.executable, "inputs": [*prepared_inputs, record(staged)], "scope": scope_record,
        "code": [record(path) for path in sorted(
            [OVERLAY, Path(__file__).resolve(), ROOT / "SKILL.md", ROOT / "assets/schema/config.schema.json",
             ROOT / "scripts/requirements.txt", ROOT / "scripts/audit_data.py", ROOT / "scripts/run.py",
             *(ROOT / "scripts/sizing").glob("*.py")]
        )],
    }
    write_json(output / "request.json", request)
    (output / "overlay.yaml").write_text(
        "- insert:\n    - id: kelly-research-entry\n      name: "
        + json.dumps(OVERLAY.as_uri()) + "\n"
        + "      config:\n        request: " + json.dumps(str(output / "request.json")) + "\n",
        encoding="utf-8",
    )
    print(output / "overlay.yaml")


def verify(args):
    directory = args.out.resolve(strict=True)
    request_path = directory / "request.json"
    receipt_path = directory / "platform-receipt.json"
    request, receipt = read_json(request_path), read_json(receipt_path)
    if (receipt["request_sha256"] != record(request_path)["sha256"]
            or receipt["session"]["sessionId"] != request["session_id"]
            or receipt["session"]["binding"]["purpose"] != "ordinary"):
        raise ValueError("QuantStudio receipt does not match the research request")
    items = [receipt["overlay"], *request["inputs"], *request["code"], *receipt["logs"]]
    if request["scope"]:
        items.append(request["scope"])
    research = directory / "research"
    status = receipt["status"]
    if status in {"diagnostic_completed", "research_completed"}:
        expected_audit = {"PASS": 0, "PARTIAL": 1}.get(receipt["data_gate"])
        if (receipt["engine_exit"] != 0 or expected_audit is None or receipt["audit_exit"] != expected_audit
                or (status == "research_completed" and expected_audit != 0)):
            raise ValueError("Unexpected audit or engine exit code for completed run")
        ready = {item["path"] for item in receipt["platform_outputs"]["results"] if item["status"] == "ready"}
        if ready != {"research/io_index.json", "research/metrics.csv", "research/conclusion.md"}:
            raise ValueError("QuantStudio did not expose all three research result paths")
        index = read_json(research / "io_index.json")
        required = {Path(item["path"]).name for item in index["outputs"]}
        if not RESEARCH_ARTIFACTS - {"io_index.json"} <= required:
            raise ValueError("Research index is missing expected outputs")
        for item in index["outputs"]:
            path = Path(item["path"]).resolve()
            if not path.is_relative_to(research) or record(path)["sha256"] != item["sha256"]:
                raise ValueError(f"Research index hash mismatch: {item['path']}")
        items.extend(receipt["artifacts"])
        if not RESEARCH_ARTIFACTS <= {Path(item["path"]).name for item in receipt["artifacts"]}:
            raise ValueError("Platform receipt is missing expected outputs")
    elif status != "audit_rejected" or receipt["engine_exit"] is not None or receipt["audit_exit"] in {None, 0}:
        raise ValueError(f"Research entry failed. Read {receipt_path}")
    for item in items:
        if record(Path(item["path"])) != item:
            raise ValueError(f"Evidence hash mismatch: {item['path']}")
    report = {
        "verified_at_utc": now(), "session_id": request["session_id"], "status": status,
        "data_gate": receipt["data_gate"], "platform_receipt": record(receipt_path),
        "request": record(request_path), "verified_files": len(items),
    }
    write_json(directory / "verification.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--config", required=True, type=Path)
    prep.add_argument("--input-root", type=Path, default=ROOT)
    prep.add_argument("--out", required=True, type=Path)
    prep.add_argument("--diagnostic", action="store_true")
    prep.add_argument("--scope", type=Path, help="执行前已落盘的诊断或回放范围说明")
    prep.add_argument("--evidence", type=Path, action="append", default=[],
                      help="纳入会话输入哈希的附加证据文件，可重复指定")
    prep.set_defaults(action=prepare)
    check = commands.add_parser("verify")
    check.add_argument("--out", required=True, type=Path)
    check.set_defaults(action=verify)
    args = parser.parse_args()
    try:
        args.action(args)
    except (KeyError, OSError, TypeError, ValueError, yaml.YAMLError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
