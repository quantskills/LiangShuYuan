#!/usr/bin/env python3
"""Capture and reconcile read-only evidence from the official Panda contest CLI."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


PRIVATE = re.compile(
    r"token|password|secret|credential|authorization|cookie|api.?key|access.?key|phone|email|"
    r"real.?name|id.?card|username|^user$|^accountId$", re.I,
)
SYMBOL = re.compile(r"([A-Z]+\d{3,4}[A-Z]?)(?:\.([A-Z]+))?", re.I)
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}")
QUERIES = {
    "whoami", "doctor", "account", "snapshot", "contract-spec", "orders", "trades", "operation", "plan",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def redact(value):
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items() if not PRIVATE.search(k)}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def query(args, *command):
    if command[0] not in QUERIES or (command[0] in {"operation", "plan"}
            and (len(command) != 3 or command[1] != "show")):
        raise ValueError("Only supported read-only requests are allowed")
    env = {**os.environ, "PANDA_TRADE_HOME": str(args.auth_home.resolve()),
           "PANDA_API_BASE": "https://www.pandaaiquant.com"}
    env.pop("PANDA_CLIENT_ID", None)
    env.pop("NODE_OPTIONS", None)
    try:
        process = subprocess.run(
            [args.node, str(args.cli.resolve(strict=True)), *command, "--json"],
            env=env, capture_output=True, timeout=40, check=False,
        )
    except subprocess.TimeoutExpired:
        return {"command": list(command), "exit_code": None, "error": "timeout"}, {}
    try:
        body = json.loads(process.stdout)
        if not isinstance(body, dict) or type(body.get("ok")) is not bool:
            raise ValueError("Expected a Panda CLI JSON envelope")
    except (UnicodeError, ValueError):
        body = {"ok": False, "error": {"code": "unparseable_cli_response"}}
    data = body.get("data")
    proof = {"command": list(command), "exit_code": process.returncode,
             "stdout_sha256": digest(process.stdout), "response": redact(body)}
    return proof, data if process.returncode == 0 and body["ok"] and data is not None else {}


def contest_state(path):
    if not path or not path.is_file():
        return {}, {"present": False}
    raw = path.read_bytes()
    value = json.loads(raw)
    return value, {"present": True, "sha256": digest(raw), "enabled": value.get("enabled"),
                   "identity_present": bool(value.get("identity")), "plan_count": len(value["plans"])}


def same_contract(left, right):
    a, b = (SYMBOL.fullmatch(str(value).upper()) for value in (left, right))
    return bool(a and b and a[1] == b[1] and (not a[2] or not b[2] or a[2] == b[2]))


def same_order(row, params, order_id, identity):
    code = row.get("contractCode")
    exchange = row.get("exchange")
    if exchange and isinstance(code, str):
        if "." in code and code.rsplit(".", 1)[-1].upper() != str(exchange).upper():
            return False
        if "." not in code:
            code += "." + str(exchange)
    return (row.get("orderId") == order_id and same_contract(code, params["contractCode"])
            and row.get("side") == params["side"] and row.get("offset") == params["offset"]
            and all(key not in row or row[key] == identity[key] for key in ("accountId", "contestId")))


def numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def account_fields(snapshot):
    account = snapshot.get("account") if isinstance(snapshot, dict) else None
    if not isinstance(account, dict):
        return {}
    fields = {"equity": account.get("totalProfit", account.get("equity")),
              "available": account.get("availableFunds"), "margin": account.get("margin"),
              "frozen": account.get("frozenCapital"), "daily_fees": account.get("cost")}
    return {key: value for key, value in fields.items() if numeric(value)}


def snapshot_day(snapshot):
    account = snapshot.get("account") if isinstance(snapshot, dict) else None
    if not isinstance(account, dict):
        return None
    date = str(account.get("tradeDate", "")).replace("-", "")
    return date if re.fullmatch(r"\d{8}", date) else None


def account_binding(identity):
    account, contest = (identity.get(key) for key in ("accountId", "contestId"))
    if not account or not contest:
        return None
    return digest(json.dumps([account, contest], ensure_ascii=False).encode())


def account_changes(before, identity, plan, current, trade_day):
    if not before:
        return {}
    prior = json.loads(before.read_text(encoding="utf-8"))
    prior_end = datetime.fromisoformat(prior["ended_at_utc"])
    epoch = plan.get("createdAtEpoch")
    if numeric(epoch):
        created_ms = epoch * 1000
    else:
        created = plan["createdAt"]
        created_ms = (float(created) if numeric(created)
                      else datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp() * 1000)
    if (prior["status"] != "readonly_connected" or prior["account_binding"] != account_binding(identity)
            or prior_end.timestamp() * 1000 >= created_ms):
        raise ValueError("Baseline snapshot must be from the same account before plan creation")
    previous = prior.get("account_snapshot", {})
    changes = {key: current[key] - previous[key] for key in current.keys() & previous.keys()
               if numeric(previous[key])}
    if trade_day is None or prior.get("account_trade_day") != trade_day:
        changes.pop("daily_fees", None)
    return changes


def trade_pages(run_query, trade_day):
    """Read a bounded cursor chain. Any incomplete page prevents claims about total fills."""
    command = ("trades", "--date", trade_day, "--count", "200")
    next_cursor = None
    cursors = set()
    for _ in range(10):
        page_args = ("--last-id", next_cursor) if next_cursor else ()
        trades, meta = run_query(*command, *page_args, include_meta=True)
        if not isinstance(trades, list):
            raise ValueError("Official trade query did not return a trade list")
        yield from trades
        if meta.get("hasMore") is not True:
            return
        value = meta.get("nextLastId")
        next_cursor = str(value) if value is not None else None
        if not next_cursor or not ID.fullmatch(next_cursor) or next_cursor in cursors:
            raise ValueError("Official trade query returned a missing or repeated cursor")
        cursors.add(next_cursor)
    raise ValueError("Trade query reached its page limit")


def reconcile(args, run_query, identity, state):
    if not account_binding(identity):
        raise ValueError("Official CLI has no authenticated account and contest binding")
    if args.remote_plan:
        plan = run_query("plan", "show", args.plan_id)
        if not isinstance(plan, dict) or plan.get("planId") != args.plan_id:
            raise ValueError("Official Plan response did not identify the requested plan")
        plan_identity = {key: plan[key] for key in ("accountId", "contestId") if key in plan}
        params = (plan.get("parameters") or (plan.get("details") or {}).get("parameters"))
        if not params and len(plan.get("legs") or []) == 1:
            params = plan["legs"][0]
    else:
        plan = next((row for row in state.get("plans", []) if row["id"] == args.plan_id), {})
        plan_identity = plan.get("identity") or {}
        if not all(plan_identity.get(key) for key in ("accountId", "contestId")):
            raise ValueError("No matching QuantStudio plan with account and contest binding")
        params = (plan.get("details") or {}).get("parameters")
    if not plan or plan.get("operation") != "place_order":
        raise ValueError("No matching place_order plan")
    if any(identity[key] != value for key, value in plan_identity.items()
           if key in {"accountId", "contestId"}):
        raise ValueError("Panda login and plan belong to different accounts or contests")
    if (not isinstance(params, dict) or params.get("side") not in {"buy", "sell"}
            or params.get("offset") not in {"open", "close"} or type(params.get("volume")) is not int
            or params["volume"] <= 0):
        raise ValueError("The place_order plan did not expose a single frozen order")
    op_id = plan.get("operationId")
    if not isinstance(op_id, str) or not ID.fullmatch(op_id):
        raise ValueError("Plan has no queryable operation receipt")
    if not same_contract(args.symbol, params.get("contractCode")):
        raise ValueError("Requested contract differs from the QuantStudio plan")
    op = run_query("operation", "show", op_id)
    if (not isinstance(op, dict) or op.get("operationId") != op_id
            or ("planId" in op and op["planId"] != args.plan_id)):
        raise ValueError("Operation response did not identify the submitted operation")
    ids = {row["orderId"] for source in (plan.get("result") or {}, op)
           for field in ("latestOrder", "result") if isinstance(row := source.get(field), dict)
           and row.get("orderId")}
    if len(ids) != 1 or not ID.fullmatch(order_id := next(iter(ids))):
        raise ValueError("Operation and QuantStudio plan did not identify a unique order")
    orders = run_query("orders", "--date", args.trade_day, "--order-id", order_id)
    if not isinstance(orders, list) or len(matched := [row for row in orders
            if same_order(row, params, order_id, identity)]) != 1:
        raise ValueError("Official order does not uniquely match the frozen order")
    order = matched[0]
    fills = {}
    for row in trade_pages(run_query, args.trade_day):
        if not same_order(row, params, order_id, identity):
            continue
        trade_id = row.get("tradeId")
        if not trade_id or (trade_id in fills and fills[trade_id] != row):
            raise ValueError("Trade identifier is missing or conflicting")
        fills[trade_id] = row
    if any(type(row.get("volume")) is not int or row["volume"] <= 0
           or not numeric(row.get("price")) or row["price"] <= 0 or not row.get("tradeTime")
           for row in fills.values()):
        raise ValueError("At least one matching trade has invalid fill fields")
    volume = sum(row["volume"] for row in fills.values())
    expected, placed = params["volume"], order.get("volume", order.get("quantity"))
    reported = order.get("filledVolume", order.get("filledQuantity"))
    if not volume or placed != expected or volume != reported or volume > expected:
        raise ValueError("Fill volume cannot be reconciled to the official order; verify trading date and complete receipts")
    fees = [row.get("cost", row.get("commission")) for row in fills.values()]
    snapshot = run_query("snapshot")
    account = account_fields(snapshot)
    day = snapshot_day(snapshot)
    changes = account_changes(args.before, identity, plan, account, day)
    fill_fees = sum(fees) if all(numeric(fee) for fee in fees) else None
    fee_change = changes.get("daily_fees") if day == args.trade_day else None
    fee_difference = fee_change - fill_fees if fee_change is not None and fill_fees is not None else None
    return {
        "plan_id": args.plan_id, "session_id": plan.get("sessionId"), "operation_id": op_id,
        "operation_status": op.get("status"), "order_id": order_id,
        "filled_lots": volume, "ordered_lots": placed, "trade_ids": list(fills),
        "weighted_fill_price": sum(row["price"] * row["volume"] for row in fills.values()) / volume,
        "fees": fill_fees,
        "account_snapshot_after": account, "account_trade_day": day,
        "account_delta_since_snapshot": changes,
        "matched_fee_snapshot": {"change": fee_change, "difference": fee_difference,
                                 "matches": abs(fee_difference) < 0.005 if fee_difference is not None else None},
        "accounting_status": "Account deltas include unrelated activity and valuation changes",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("probe", "reconcile"))
    parser.add_argument("--cli", required=True, type=Path, help="Official Panda CLI bin/panda.js")
    parser.add_argument("--node", default="node")
    parser.add_argument("--auth-home", required=True, type=Path)
    parser.add_argument("--state", type=Path, help="QuantStudio contest state.json")
    parser.add_argument("--remote-plan", action="store_true", help="Read a plan frozen via official Panda CLI")
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--plan-id")
    parser.add_argument("--trade-day", help="Competition trading day in YYYYMMDD")
    parser.add_argument("--before", type=Path, help="Optional probe evidence captured before plan creation")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if not SYMBOL.fullmatch(args.symbol):
        parser.error("Use a specific futures contract")
    if args.command == "reconcile":
        if ((not args.state and not args.remote_plan) or not args.plan_id
                or not ID.fullmatch(args.plan_id) or not args.trade_day):
            parser.error("reconcile requires --state or --remote-plan, plus --plan-id and --trade-day")
        try:
            datetime.strptime(args.trade_day, "%Y%m%d")
        except ValueError:
            parser.error("Invalid competition trading day")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    proof = {"started_at_utc": datetime.now(timezone.utc).isoformat(),
             "mode": args.command, "symbol": args.symbol, "requests": []}

    def run_query(*command, include_meta=False):
        entry, payload = query(args, *command)
        proof["requests"].append(entry)
        if include_meta:
            meta = entry.get("response", {}).get("meta")
            return payload, meta if isinstance(meta, dict) else {}
        return payload

    try:
        state, proof["platform_state"] = contest_state(args.state)
        identity = run_query("whoami")
        if args.command == "probe":
            run_query("doctor")
            spec = run_query("contract-spec", args.symbol)
            account = run_query("account")
            proof["status"] = ("login_required" if identity.get("loggedIn") is False
                               or proof["requests"][0].get("response", {}).get("data") == {"loggedIn": False}
                               else "readonly_connected" if identity.get("loggedIn") and account
                               else "readonly_unavailable")
            proof["contract_spec_available"] = bool(spec)
            if proof["status"] == "readonly_connected":
                proof["account_binding"] = account_binding(identity)
                snapshot = run_query("snapshot")
                proof["account_snapshot"] = account_fields(snapshot)
                proof["account_trade_day"] = snapshot_day(snapshot)
        else:
            proof["reconciliation"] = reconcile(args, run_query, identity, state)
            proof["status"] = "fills_reconciled"
    except (OSError, KeyError, TypeError, ValueError) as exc:
        proof.update(status="blocked", error=str(exc))
    proof["ended_at_utc"] = datetime.now(timezone.utc).isoformat()
    evidence = args.out / "contest-evidence.json"
    evidence.write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{proof['status']}: {evidence}")
    return 0 if proof["status"] in {"readonly_connected", "fills_reconciled"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
