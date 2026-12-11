"""Run a bounded RSI development study with independent source and fill reviews."""
import ast
from datetime import datetime, timezone
import hashlib
import operator
from pathlib import Path
import re
import sys
import zipfile

from datetime import date
import json
from string import Formatter

PROJECT = Path("/home/coder/project/projects/proj_aa6bfc2c")

BASE = Path("reports/task2_full_history_cohort_20261117T145823249642Z/results")

BASE_RECEIPT = "b20ab10f2a1258fec53cd67b3a1ef932c7b837a4f630f5d4f9d31f293de09fb7"

RUNTIME_NAME = "task2_native_cohort_v090r3_runtime.zip"

RUNTIME_SHA = "77a60cb8599f7e68d4d53e5de09a47265fcf9297d2dcdf8d87ada48537111188"

CELL = "rsi_A2511_DCE"

PARAMETER = "rsi_out"

ALLOWED_VALUES = tuple(float(value) for value in range(42, 50))

CHANGE_PREFIX = "{old_value} → {new_value}。"

LAST_DAY = date(2025, 12, 31)

WHEEL = "backtrader-1.9.78.123-py2.py3-none-any.whl"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()

def write(path, data):
    with path.open("xb") as stream:
        stream.write(encode(data))

def read(path):
    def unique(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError("Duplicate JSON key")
        return obj

    def reject_nonfinite(value):
        raise ValueError("Nonfinite JSON value: " + value)

    return json.loads(path.read_bytes(), object_pairs_hook=unique, parse_constant=reject_nonfinite)

def project_file(project, name):
    path = (project / name).resolve()
    if not path.is_relative_to(project):
        raise ValueError("File escapes the declared EVO project")
    return path

def frozen_case(project):
    base = project_file(project, BASE)
    receipt = base / "receipt.json"
    if sha(receipt) != BASE_RECEIPT:
        raise ValueError("The frozen development cohort differs")
    index = read(receipt)["output_sha256"]
    cell = base / "cells" / CELL
    names = ("inputs/market.json", "inputs/settings.json", f"inputs/{WHEEL}",
             "baseline/strategy.py", "baseline/run.json", "baseline/facts.json")
    hashes = {}
    for name in names:
        path = cell / name
        hashes[name] = sha(path)
        if index[path.relative_to(base).as_posix()] != hashes[name]:
            raise ValueError("Case input/output changed: " + name)
    settings = read(cell / "inputs/settings.json")
    market = read(cell / "inputs/market.json")
    dates = [date.fromisoformat(f"{r['date'][:4]}-{r['date'][4:6]}-{r['date'][6:8]}")
             if re.fullmatch(r"\d{8}", r["date"]) else date.fromisoformat(r["date"]) for r in market]
    if (settings["formal_holdout_run"] is not False or not dates or max(dates) > LAST_DAY
            or any(row["symbol"] != settings["contract"] for row in market)):
        raise ValueError("The case must use the frozen single-contract development dates")
    run = read(cell / "baseline/run.json")
    if run["settings"] != settings or run["source_sha256"] != hashes["baseline/strategy.py"]:
        raise ValueError("Archived baseline identity differs from case inputs")
    return cell, hashes, settings, dates

def parameter_literal(source, parameter):
    """Resolve one directly declared numeric Backtrader parameter without executing Python."""
    tree = ast.parse(source)
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TheStrategy"]
    if len(classes) != 1:
        raise ValueError("Expected one top-level TheStrategy class")
    assignments = [
        node for node in classes[0].body if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "params" for target in node.targets)
    ]
    if len(assignments) != 1:
        raise ValueError("Expected one direct TheStrategy.params assignment")
    expression = assignments[0].value
    if (isinstance(expression, ast.Call) and isinstance(expression.func, ast.Name)
            and expression.func.id == "dict" and not expression.args):
        matches = [item.value for item in expression.keywords if item.arg == parameter]
        if any(item.arg is None for item in expression.keywords):
            raise ValueError("Unpacked parameter values are unsupported")
    elif isinstance(expression, ast.Tuple) and all(
        isinstance(item, ast.Tuple) and len(item.elts) == 2 for item in expression.elts
    ):
        matches = [val for key, val in (item.elts for item in expression.elts)
                   if isinstance(key, ast.Constant) and key.value == parameter]
    else:
        raise ValueError("Unsupported parameter declaration")
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one literal declaration of {parameter}")
    literal = matches[0]
    if not isinstance(literal, ast.Constant) or type(literal.value) not in (int, float):
        raise ValueError(f"{parameter} is not a direct numeric literal")
    if literal.lineno != literal.end_lineno:
        raise ValueError("Expected one line for the parameter literal")
    return literal

def candidate_source(original, parameter, replacement_line):
    literal = parameter_literal(original, parameter)
    lines = original.splitlines(keepends=True)
    line = lines[literal.lineno - 1]
    prefix = line[:literal.col_offset]
    suffix = line[literal.end_col_offset:]
    if not isinstance(replacement_line, str) or "\n" in replacement_line or "\r" in replacement_line:
        raise ValueError("Supply exactly one Python replacement line")
    new_line = replacement_line.encode("utf-8") + line[len(line.rstrip(b"\r\n")):]
    pattern = re.escape(prefix) + rb"[0-9]+(?:\.[0-9]+)?" + re.escape(suffix)
    if not re.fullmatch(pattern, new_line):
        raise ValueError("The replacement line must preserve everything except the target numeric literal")
    lines[literal.lineno - 1] = new_line
    return b"".join(lines)

def parameter_preflight(original, candidate, proposal, parameter, allowed_values, used_values):
    before = parameter_literal(original, parameter).value
    after = parameter_literal(candidate, parameter).value
    actual = {"parameter": parameter, "old_value": before, "new_value": after}
    declared = proposal.get("declared_change")
    audit = {"actual_change": actual, "declared_change": declared,
             "source_value_types": {"old_value": type(before).__name__, "new_value": type(after).__name__}}
    if (not isinstance(declared, dict) or declared.keys() != actual.keys()
            or any(type(declared[key]) is not type(value) or declared[key] != value for key, value in actual.items())):
        return dict(audit, status="rejected", reason="declared_change does not match the Python AST")
    if type(after) is not type(before) or after == before or after not in allowed_values or after in used_values:
        return dict(audit, status="rejected", reason="The observed parameter is unchanged, out of range, previously tried, or of the wrong type")
    template = proposal.get("hypothesis_template")
    if not isinstance(template, str) or not 16 <= len(template.strip()) <= 1200:
        return dict(audit, status="rejected", reason="hypothesis_template must contain 16 to 1200 characters")
    try:
        fields = list(Formatter().parse(template))
    except ValueError:
        return dict(audit, status="rejected", reason="hypothesis_template contains invalid braces")
    if (not template.startswith(CHANGE_PREFIX)
            or [key for _, key, _, _ in fields if key is not None] != ["old_value", "new_value"]
            or any(re.search(r"\d", text) or spec or conversion or "{" in text or "}" in text
                   for text, _, spec, conversion in fields)):
        return dict(audit, status="rejected",
                    reason=f"Start with {CHANGE_PREFIX!r}, then give the mechanism without digits or further fields")
    return dict(audit, status="accepted",
                rendered_hypothesis=template.format(old_value=before, new_value=after))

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
