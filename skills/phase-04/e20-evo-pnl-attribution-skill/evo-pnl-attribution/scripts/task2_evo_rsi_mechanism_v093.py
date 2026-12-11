"""Run a bounded RSI development study with independent source and fill reviews."""
import ast
from datetime import datetime, timezone
import hashlib
import operator
from pathlib import Path
import re
import sys
import zipfile

from task2_evo_parameter_iteration_v092 import (
    ALLOWED_VALUES, BASE, PARAMETER, PROJECT, RUNTIME_NAME, RUNTIME_SHA, candidate_source,
    encode, frozen_case, parameter_literal, parameter_preflight, project_file, read, sha, write,
)

PLAN_NAME = "task2_v093_rsi_study_plan.json"
EXIT_KEYS = {"long": "SIGNAL_LONGEXIT", "short": "SIGNAL_SHORTEXIT"}
PREDICTIONS = {"exit_changes", "no_exit_changes"}
OPERATORS = {">": operator.gt, "<": operator.lt}
METRICS = ("net_pnl", "fills", "max_drawdown_cny", "terminal_open_net_pnl", "maximum_residual")


def source_exits(source):
    """Read the two direct RSI registrations and their signs from the actual Python."""
    text = source.decode("utf-8")
    strategy, = [n for n in ast.parse(text).body if isinstance(n, ast.ClassDef) and n.name == "TheStrategy"]
    initializer, = [n for n in strategy.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"]
    gates = {}
    for node in initializer.body:
        call = node.value if isinstance(node, ast.Expr) else None
        if not isinstance(call, ast.Call) or ast.unparse(call.func) != "self.signal_add" or not call.args:
            continue
        tag = ast.unparse(call.args[0])
        for side, key in EXIT_KEYS.items():
            if tag != f"bt.{key}":
                continue
            if side in gates or len(call.args) != 2 or call.keywords:
                raise ValueError(f"Unsupported or duplicate {key} registration")
            gate = call.args[1]
            signed_negative = isinstance(gate, ast.UnaryOp) and isinstance(gate.op, ast.USub)
            test = gate.operand if signed_negative else gate
            if (signed_negative != (side == "long") or not isinstance(test, ast.Compare)
                    or len(test.ops) != 1 or ast.unparse(test.left) != "rsi"
                    or ast.unparse(test.comparators[0]) != "self.p.rsi_out"
                    or type(test.ops[0]) not in (ast.Lt, ast.Gt)):
                raise ValueError(f"Unsupported {side} RSI exit expression")
            op = ">" if isinstance(test.ops[0], ast.Gt) else "<"
            gates[side] = {"comparison": op, "line": node.lineno, "source": ast.get_source_segment(text, node)}
    if set(gates) != set(EXIT_KEYS):
        raise ValueError("Both explicitly registered exit predicates are required")
    return gates


def mechanism_facts(original, candidate):
    rules = source_exits(candidate)
    if source_exits(original) != rules:
        raise ValueError("Exit predicates changed outside the threshold intervention")
    before = parameter_literal(original, PARAMETER).value
    after = parameter_literal(candidate, PARAMETER).value
    if after == before:
        raise ValueError("Exit threshold did not change")
    midpoint = (before + after) / 2
    result = {}
    for side, rule in rules.items():
        comparison = OPERATORS[rule["comparison"]]
        old_trigger, new_trigger = comparison(midpoint, before), comparison(midpoint, after)
        if old_trigger == new_trigger:
            raise ValueError("Threshold change has no interior witness")
        result[side] = dict(rule, trigger_change="wider" if new_trigger else "narrower",
                            witness={"rsi": midpoint, "original": old_trigger, "candidate": new_trigger})
    return result


def claim_errors(claims, facts, *, cite_lines=False):
    keys = ("comparison", "trigger_change", "line") if cite_lines else ("comparison", "trigger_change")
    if not isinstance(claims, dict) or claims.keys() != facts.keys():
        return ["Supply both long and short exit claims"]
    errors = []
    for side, fact in facts.items():
        row = claims[side]
        if not isinstance(row, dict) or row.keys() != set(keys):
            errors.append(f"{side}: expected fields {', '.join(keys)}")
            continue
        for key in keys:
            if type(row[key]) is not type(fact[key]) or row[key] != fact[key]:
                errors.append(f"{side}.{key}: received {row[key]!r}, source gives {fact[key]!r} (line {fact['line']})")
    return errors


def filled_trades(run, gates, threshold):
    """Join fills to actual intent IDs and reconstruct one-lot entries and exits."""
    events = {event["seq"]: event for event in run["events"]}
    completed = {e["payload"]["order_ref"]: e for e in events.values()
                 if e["kind"] == "order_status_delivered" and e["payload"]["status"] == "Completed"}
    observations = {o["day"]: o["indicators"].get("1:RSI", {}).get("rsi") for o in run["opinions"]}
    trades = {}
    active = None
    if len(completed) != len(run["fills"]):
        raise ValueError("Completed events and fills are not one-to-one")
    for fill in run["fills"]:
        event = completed[fill["order_ref"]]
        intent = events[event["parent_seq"]]
        signed = fill["executed_size"]
        if (intent["kind"] != "order_intent" or event["payload"] != fill
                or intent["payload"]["order_ref"] != fill["order_ref"]
                or intent["bar_label"] != fill["created_bar"] or fill["executed_bar"] <= fill["created_bar"]
                or abs(signed) != 1):
            raise ValueError("A fill cannot be joined to the supported one-lot order history")
        record = {"intent_seq": intent["seq"], "fill_seq": event["seq"], "intent_day": fill["created_bar"],
                  "fill_day": fill["executed_bar"], "price": fill["executed_price"], "commission": fill["commission"],
                  "rsi_at_intent": observations.get(intent["bar_label"])}
        if active is None:
            side = "long" if signed > 0 else "short"
            key = (side, fill["executed_bar"])
            if key in trades or intent["payload"]["position_before_submit"] != 0:
                raise ValueError("Ambiguous trade entry for a one-lot run")
            active = {"side": side, "entry": record, "exit": None}
            trades[key] = active
        else:
            side = active["side"]
            if intent["payload"]["position_before_submit"] != -signed or (signed > 0) != (side == "short"):
                raise ValueError("Unexpected reversal or concurrent order in single-lot replay")
            rsi = record["rsi_at_intent"]
            record["exit_condition_true_at_intent"] = (
                OPERATORS[gates[side]["comparison"]](rsi, threshold) if rsi is not None else None
            )
            active["exit"] = record
            active = None
    return trades


def log_feedback(original_run, candidate_run, facts, change, predictions):
    old = filled_trades(original_run, facts, change["old_value"])
    new = filled_trades(candidate_run, facts, change["new_value"])
    paired = []
    for key in sorted(old.keys() & new.keys()):
        left, right = old[key], new[key]
        lday = left["exit"]["fill_day"] if left["exit"] else None
        rday = right["exit"]["fill_day"] if right["exit"] else None
        timing = ("same" if lday == rday else "open_vs_closed" if not lday or not rday
                  else "earlier" if rday < lday else "later")
        paired.append({"side": key[0], "entry_fill_day": key[1], "original": left,
                       "candidate": right, "exit_timing": timing})
    unmatched = {"original": [old[key] for key in sorted(old.keys() - new.keys())],
                 "candidate": [new[key] for key in sorted(new.keys() - old.keys())]}
    counts = {}
    for side in EXIT_KEYS:
        same_side = [row for row in paired if row["side"] == side]
        observed = {k: sum(row["exit_timing"] == k for row in same_side)
                    for k in ("earlier", "later", "same", "open_vs_closed")}
        changed = observed["earlier"] + observed["later"]
        comparable = changed + sum(row["exit_timing"] == "same" and row["original"]["exit"] is not None
                                   for row in same_side)
        verdict = ("insufficient" if not comparable else "observed" if
                   bool(changed) == (predictions[side] == "exit_changes") else "not_observed")
        counts[side] = dict(observed, completed_pairs=comparable, prediction=predictions[side], verdict=verdict)
    return {"paired_by": ["side", "entry_fill_day"], "paired": paired, "unmatched": unmatched, "counts": counts,
            "scope": "Recorded exits on paired entry dates. A true predicate on the intent day does not identify the engine's decision branch."}


def object_hash(value):
    return hashlib.sha256(encode(value)).hexdigest()


def checkpoints(project, execution, plan_hash):
    attempts = {}
    completed = {}
    for area in ("reports", ".tmp"):
        for path in (project / area).rglob(f"{execution}_*/stage.json"):
            stage = read(path)
            if stage["plan_sha256"] != plan_hash or stage["execution_id"] != execution:
                raise ValueError("Frozen execution plan changed")
            number = stage["round"]
            for name, expected in stage["inputs_sha256"].items():
                if sha(path.parent / name) != expected:
                    raise ValueError(f"Stage evidence changed: {name}")
            if stage["status"] == "rejected":
                key = (number, stage["attempt"])
                if key in attempts:
                    raise ValueError("Duplicate rejection receipt")
                attempts[key] = (path.parent, stage)
            if stage["status"] == "engine_started":
                receipt = path.parent / "comparison_receipt.json"
                if number in completed or not receipt.is_file() or not (path.parent / "originals.zip").is_file():
                    raise ValueError("Duplicate or incomplete replay; verify the original job before resuming")
                result = read(receipt)
                if (result["plan_sha256"] != plan_hash or result["round"] != number
                        or result["input_sha256"] != stage["inputs_sha256"]["context.json"]):
                    raise ValueError("Replay receipt does not bind to its stage")
                for name, expected in result["output_sha256"].items():
                    if sha(path.parent / name) != expected:
                        raise ValueError(f"Replay evidence changed: {name}")
                completed[number] = (path.parent, result)
    if set(completed) != set(range(1, len(completed) + 1)):
        raise ValueError("Replay sequence is incomplete")
    for number, (_, result) in completed.items():
        parent = sha(completed[number - 1][0] / "comparison_receipt.json") if number > 1 else None
        if result["previous_receipt_sha256"] != parent:
            raise ValueError("Replay ancestry changed")
    return completed, attempts


def run(project, cwd, runtime, plan):
    project, cwd = project.resolve(), cwd.resolve()
    if not any(cwd.is_relative_to(project / area) and cwd != project / area for area in ("reports", ".tmp")):
        raise ValueError("Run in the isolated EVO job directory")
    execution, rounds = plan["execution_id"], plan["rounds"]
    if (set(plan) != {"execution_id", "rounds"} or not re.fullmatch(r"task2_v093_rsi_[a-z0-9_]{1,64}", execution)
            or type(rounds) is not int or not 1 <= rounds <= len(ALLOWED_VALUES) - 1):
        raise ValueError("Use a fresh RSI execution ID and 1 to 7 rounds")
    return run_serial(project, cwd, runtime, plan, execution, rounds)


def native_project(cwd, script):
    """Find the project from the official job or its uploaded entry, without scanning other projects."""
    roots = [PROJECT, script.resolve().parent]
    roots.extend(path.parent for path in cwd.resolve().parents if path.name in ("reports", ".tmp"))
    for root in dict.fromkeys(roots):
        if (root / PLAN_NAME).is_file() and (root / RUNTIME_NAME).is_file() and (root / BASE / "receipt.json").is_file():
            return root
    raise ValueError(f"Cannot find the frozen RSI inputs from the job root: cwd={cwd}, entry={script}")


def run_serial(project, cwd, runtime, plan, execution, rounds):
    plan_hash = object_hash(plan)
    if sha(runtime) != RUNTIME_SHA:
        raise ValueError("Frozen runtime changed")
    cell, hashes, settings, dates = frozen_case(project)
    completed, rejected = checkpoints(project, execution, plan_hash)
    number = len(completed) + 1
    if number > rounds:
        last, _ = completed[rounds]
        return {"status": "complete", "new_replays": 0, "receipt_path": str(last / "comparison_receipt.json")}
    prior_dir, prior = completed.get(number - 1, (None, None))
    old_receipt_hash = sha(prior_dir / "comparison_receipt.json") if prior else None
    old_feedback = None
    if prior:
        old_feedback = {k: prior[k] for k in ("actual_change", "metrics", "pnl_contributions", "mechanism")}
        old_feedback["exit_counts"] = prior["fill_feedback"]["counts"]
        old_feedback["changed_paired_exits"] = [
            {"side": row["side"], "entry_fill_day": row["entry_fill_day"], "exit_timing": row["exit_timing"],
             "original_exit": row["original"]["exit"], "candidate_exit": row["candidate"]["exit"]}
            for row in prior["fill_feedback"]["paired"] if row["exit_timing"] != "same"
        ]
        old_feedback["fill_feedback_path"] = (prior_dir / "fill_feedback.json").relative_to(project).as_posix()
        old_feedback["fill_feedback_sha256"] = prior["output_sha256"]["fill_feedback.json"]
    history = sorted((key[1], folder, body) for key, (folder, body) in rejected.items() if key[0] == number)
    attempt = len(history)
    if [i for i, _, _ in history] != list(range(attempt)):
        raise ValueError("Invalid correction sequence")
    if attempt > 2:
        return {"status": "corrections_exhausted", "new_replays": 0, "stage_path": str(history[-1][1] / "stage.json")}
    suffix = f"_round{number:02d}_attempt{attempt:02d}"
    proposal_name = execution + suffix + "_proposal.json"
    review_name = execution + suffix + "_review.json"
    output = cwd / (execution + "_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    output.mkdir()
    original = cell / "baseline/strategy.py"
    original_bytes = original.read_bytes()
    literal = parameter_literal(original_bytes, PARAMETER)
    used = [result["actual_change"]["new_value"] for _, result in completed.values()]
    baseline = read(cell / "baseline/facts.json")
    fix = history[-1][2]["feedback"] if history else None
    same_value = fix.get("same_candidate_value") if fix else None
    allowed = [v for v in ALLOWED_VALUES if v != literal.value and v not in used and (same_value is None or v == same_value)]
    context = {"execution_id": execution, "round": number, "attempt": attempt, "rounds": rounds,
               "plan_sha256": plan_hash, "source": original_bytes.decode("utf-8"), "hashes": hashes,
               "frozen_settings": settings, "days": len(dates), "first_date": min(dates).isoformat(),
               "last_date": max(dates).isoformat(), "parameter": PARAMETER, "old_value": literal.value,
               "original_parameter_line": original_bytes.decode("utf-8").splitlines()[literal.lineno - 1],
               "allowed_values": allowed, "used": used, "baseline_metrics": {key: baseline[key] for key in METRICS},
               "previous_feedback": old_feedback, "previous_receipt_sha256": old_receipt_hash,
               "correction_feedback": fix, "proposal_relpath": proposal_name, "formal_holdout_run": False}
    context_file = output / "context.json"
    write(context_file, context)
    input_hash = sha(context_file)
    info = {"round": number, "attempt": attempt, "context_path": str(context_file),
            "input_sha256": input_hash, "proposal_relpath": proposal_name, "new_replays": 0}
    proposal_path = project_file(project, proposal_name)
    if not proposal_path.is_file():
        return dict(info, status="awaiting_proposal")
    proposal_file = output / "proposal.original.json"
    proposal_file.write_bytes(proposal_path.read_bytes())
    source = output / "candidate_source.py"
    (output / "baseline_source.py").write_bytes(original_bytes)
    inventory = [context_file.name, proposal_file.name, "baseline_source.py"]
    stage = {"execution_id": execution, "plan_sha256": plan_hash, "round": number, "attempt": attempt}

    def reject(role, errors, value=None):
        feedback = {"role": role, "errors": errors, "same_candidate_value": value}
        record = dict(stage, status="rejected", feedback=feedback, candidate_engine_runs=0,
                      inputs_sha256={name: sha(output / name) for name in inventory})
        write(output / "stage.json", record)
        return dict(info, status="corrections_exhausted" if attempt == 2 else "needs_correction",
                    stage_path=str(output / "stage.json"), feedback=feedback)

    try:
        proposal = read(proposal_file)
        fields = {"input_sha256", "feedback_receipt_sha256", "declared_change", "replacement_line",
                  "exit_claims", "fill_predictions"}
        if (not isinstance(proposal, dict) or proposal.keys() != fields or proposal["input_sha256"] != input_hash
                or proposal["feedback_receipt_sha256"] != old_receipt_hash):
            raise ValueError("Proposal must match the exact author packet and prior-receipt binding")
        predictions = proposal["fill_predictions"]
        if not isinstance(predictions, dict) or predictions.keys() != EXIT_KEYS.keys() or not all(
            isinstance(v, str) and v in PREDICTIONS for v in predictions.values()
        ):
            raise ValueError("Supply one structured fill prediction per side")
        source.write_bytes(candidate_source(original_bytes, PARAMETER, proposal["replacement_line"]))
        inventory.append(source.name)
        candidate = source.read_bytes()
        check = parameter_preflight(original_bytes, candidate, dict(
            proposal, hypothesis_template="{old_value} → {new_value}。用源码与成交日志复核多空阈值变化。"
        ), PARAMETER, allowed, used)
        if check["status"] != "accepted":
            raise ValueError(check["reason"])
        facts = mechanism_facts(original_bytes, candidate)
    except (ValueError, SyntaxError) as exc:
        return reject("author", [str(exc)])
    change = check["actual_change"]
    review = {"execution_id": execution, "plan_sha256": plan_hash, "round": number, "attempt": attempt,
              "candidate_sha256": sha(source), "candidate_source": candidate.decode("utf-8"),
              "baseline_sha256": hashes["baseline/strategy.py"], "baseline_source": original_bytes.decode("utf-8"),
              "review_relpath": review_name}
    packet = output / "source_review_input.json"
    write(packet, review)
    inventory.append(packet.name)
    review_path = project_file(project, review_name)
    if not review_path.is_file():
        return dict(info, status="awaiting_independent_review", review_input_path=str(packet),
                    review_input_sha256=sha(packet), review_relpath=review_name)
    review_file = output / "source_review.original.json"
    review_file.write_bytes(review_path.read_bytes())
    inventory.append(review_file.name)
    try:
        verdict = read(review_file)
        if (not isinstance(verdict, dict) or verdict.keys() != {"input_sha256", "exit_claims"}
                or verdict["input_sha256"] != sha(packet)):
            raise ValueError("The independent review does not bind to the source-only packet")
        errors = claim_errors(verdict["exit_claims"], facts, cite_lines=True)
    except ValueError as exc:
        errors = [str(exc)]
    if errors:
        return reject("reviewer", errors, change["new_value"])
    errors = claim_errors(proposal["exit_claims"], facts)
    if errors:
        return reject("author", errors, change["new_value"])

    preflight = {"parameter": check, "mechanism": facts, "author": proposal["exit_claims"],
                 "independent_review": verdict["exit_claims"], "status": "accepted"}
    write(output / "preflight.json", preflight)
    inventory.append("preflight.json")
    with zipfile.ZipFile(runtime) as archive:
        archive.extractall(output / "runtime")
    sys.path.insert(0, str(output / "runtime/scripts"))
    from research_queue import guard_candidate, run_case
    from economic_comparison import compare

    guard = guard_candidate(original, source, {"intervention": {
        "allowed_source_units": ["TheStrategy.params"], "parameter_name": PARAMETER,
    }})
    write(output / "source_guard.json", guard)
    inventory.append("source_guard.json")
    write(output / "stage.json", dict(stage, status="engine_started",
                                      inputs_sha256={name: sha(output / name) for name in inventory}))
    facts_after = run_case(source, cell / "inputs", output / "candidate")
    bridge = compare(cell / "baseline", output / "candidate", cell / "inputs/market.json")
    if max(arm["maximum_residual"] for arm in bridge["arms"].values()) > 1e-8:
        raise ValueError("Daily economic ledger does not reconcile")
    feedback = log_feedback(read(cell / "baseline/run.json"), read(output / "candidate/run.json"),
                            facts, change, predictions)
    write(output / "fill_feedback.json", feedback)
    write(output / "economic_comparison.json", bridge)
    metrics = {key: {"original": baseline[key], "candidate": facts_after[key],
                     "delta": facts_after[key] - baseline[key]} for key in METRICS}
    inventory += ["stage.json", "fill_feedback.json", "economic_comparison.json", "candidate/run.json",
                  "candidate/audit.json", "candidate/facts.json", "candidate/strategy.py",
                  "candidate/feed.csv", "candidate/original_stdout.txt"]
    for index, directory, prior_stage in history:
        for name in [*prior_stage["inputs_sha256"], "stage.json"]:
            target = f"rejection_{index:02d}_{name}"
            (output / target).write_bytes((directory / name).read_bytes())
            inventory.append(target)
    receipt = output / "comparison_receipt.json"
    write(receipt, {**stage, "formal_holdout_run": False, "candidate_engine_runs": 1,
                    "input_sha256": input_hash, "previous_receipt_sha256": old_receipt_hash,
                    "actual_change": change, "metrics": metrics, "mechanism": facts,
                    "pnl_contributions": bridge["pnl_contributions"], "fill_feedback": feedback,
                    "output_sha256": {name: sha(output / name) for name in inventory}})
    bundle = output / "originals.zip"
    with zipfile.ZipFile(bundle, "x", zipfile.ZIP_DEFLATED) as archive:
        for name in [*inventory, receipt.name]:
            archive.write(output / name, name)
    return {"status": "complete" if number == rounds else "round_complete", "round": number, "new_replays": 1,
            "receipt_path": str(receipt), "receipt_sha256": sha(receipt), "archive_path": str(bundle),
            "archive_sha256": sha(bundle), "metrics": metrics, "fill_feedback_path": str(output / "fill_feedback.json")}


if __name__ == "__main__":
    from json import dumps
    root = native_project(Path.cwd(), Path(__file__))
    result = run(root, Path.cwd(), root / RUNTIME_NAME, read(root / PLAN_NAME))
    print("NATIVE_RSI_MECHANISM " + dumps(result, ensure_ascii=False))
