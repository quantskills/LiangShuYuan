"""Bounded EVO development replay with a pre-engine source parameter audit."""

import ast
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
from string import Formatter
import sys
import zipfile


EXECUTION = "task2_v092_rsi_A2511_execution01"
PREFIX = EXECUTION + "_"
PROJECT = Path("/home/coder/project/projects/proj_aa6bfc2c")
BASE = Path("reports/task2_full_history_cohort_20261117T145823249642Z/results")
BASE_RECEIPT = "b20ab10f2a1258fec53cd67b3a1ef932c7b837a4f630f5d4f9d31f293de09fb7"
RUNTIME_NAME = "task2_native_cohort_v090r3_runtime.zip"
RUNTIME_SHA = "77a60cb8599f7e68d4d53e5de09a47265fcf9297d2dcdf8d87ada48537111188"
CELL = "rsi_A2511_DCE"
PARAMETER = "rsi_out"
ALLOWED_VALUES = tuple(float(value) for value in range(42, 50))
MAX_CORRECTIONS = 2
CHANGE_PREFIX = "{old_value} → {new_value}。"
LAST_DAY = date(2025, 12, 31)
MAX_ROUNDS = 2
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


def find_completed(project):
    rounds = {}
    for dirname in ("reports", ".tmp"):
        parent = project / dirname
        if not parent.is_dir():
            continue
        for marker in parent.rglob(f"{PREFIX}*/engine_started.json"):
            started = read(marker)
            if started["execution_id"] != EXECUTION or started["round"] in rounds:
                raise ValueError("Unexpected or duplicate replay marker")
            directory = marker.parent
            receipt = directory / "comparison_receipt.json"
            if not receipt.is_file() or not (directory / "originals.zip").is_file():
                raise ValueError("An unfinished candidate replay exists. Inspect its original job; do not replay.")
            result = read(receipt)
            if (result["execution_id"] != EXECUTION or result["round"] != started["round"]
                    or result["input_sha256"] != started["input_sha256"]
                    or result["formal_holdout_run"] is not False):
                raise ValueError("Candidate replay identity changed")
            for path, expected in result["output_sha256"].items():
                file = (directory / path).resolve()
                if not file.is_relative_to(directory.resolve()) or sha(file) != expected:
                    raise ValueError("A previous replay output changed")
            rounds[result["round"]] = (directory, result)
    if set(rounds) != set(range(1, len(rounds) + 1)) or len(rounds) > MAX_ROUNDS:
        raise ValueError("Replay sequence is inconsistent")
    for number in sorted(rounds):
        directory, result = rounds[number]
        parent = sha(rounds[number - 1][0] / "comparison_receipt.json") if number > 1 else None
        if result["previous_receipt_sha256"] != parent:
            raise ValueError("Replay sequence ancestry changed")
    return rounds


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


def find_rejections(project, number, parent_sha):
    rejections = {}
    for name in ("reports", ".tmp"):
        for path in (project / name).rglob(f"{PREFIX}*/parameter_rejected.json"):
            body = read(path)
            if body["execution_id"] != EXECUTION:
                raise ValueError("Unexpected rejection identity")
            if body["round"] != number:
                continue
            attempt = body["attempt"]
            if attempt in rejections or body["previous_receipt_sha256"] != parent_sha:
                raise ValueError("Duplicate or stale preflight rejection")
            if sha(path.parent / "proposal.original.json") != body["proposal_sha256"]:
                raise ValueError("A rejected proposal changed")
            if sha(path.parent / "context.json") != body["input_sha256"]:
                raise ValueError("A rejected proposal's context changed")
            if body["candidate_sha256"] and sha(path.parent / "candidate_source.py") != body["candidate_sha256"]:
                raise ValueError("A rejected source changed")
            rejections[attempt] = (path, body)
    if set(rejections) != set(range(len(rejections))) or len(rejections) > MAX_CORRECTIONS + 1:
        raise ValueError("Unexpected correction sequence")
    return [rejections[attempt] for attempt in sorted(rejections)]


def run(project, cwd, runtime):
    project = project.resolve()
    cwd = cwd.resolve()
    if not any(cwd.is_relative_to(project / name) and cwd != project / name for name in ("reports", ".tmp")):
        raise ValueError("Use the EVO Python job's isolated output directory, with task_dir omitted")
    if sha(runtime) != RUNTIME_SHA:
        raise ValueError("The frozen runtime differs")
    cell, hashes, settings, dates = frozen_case(project)
    completed = find_completed(project)
    number = len(completed) + 1
    if number > MAX_ROUNDS:
        directory, _ = completed[MAX_ROUNDS]
        return {"status": "complete", "receipt_path": str(directory / "comparison_receipt.json"),
                "archive_path": str(directory / "originals.zip"), "new_replays": 0}
    previous = completed.get(number - 1)
    previous_receipt = previous[0] / "comparison_receipt.json" if previous else None
    parent_sha = sha(previous_receipt) if previous_receipt else None
    rejections = find_rejections(project, number, parent_sha)
    attempt = len(rejections)
    feedback_path, feedback = rejections[-1] if rejections else (None, None)
    attempt_suffix = f"_repair{attempt:02d}" if attempt else ""
    proposal_relpath = f"{EXECUTION}_round{number:02d}{attempt_suffix}.json"
    if attempt > MAX_CORRECTIONS:
        return {"status": "corrections_exhausted", "round": number, "new_replays": 0,
                "rejection_path": str(feedback_path)}
    out = cwd / (PREFIX + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    out.mkdir(exist_ok=False)
    original = cell / "baseline/strategy.py"
    original_bytes = original.read_bytes()
    literal = parameter_literal(original_bytes, PARAMETER)
    original_line = original_bytes.decode("utf-8").splitlines()[literal.lineno - 1]
    used_values = [result["parameter_audit"]["actual_change"]["new_value"] for _, result in completed.values()]
    baseline = read(cell / "baseline/facts.json")
    metric_keys = ("net_pnl", "fills", "terminal_open_net_pnl", "max_drawdown_cny", "maximum_residual")
    context = {"execution_id": EXECUTION, "round": number, "attempt": attempt, "max_rounds": MAX_ROUNDS,
               "source": original_bytes.decode("utf-8"), "hashes": hashes, "cell": CELL,
               "parameter": PARAMETER, "old_value": literal.value, "original_parameter_line": original_line,
               "allowed_new_values": [value for value in ALLOWED_VALUES if value != literal.value and value not in used_values],
               "frozen_settings": settings, "contract_days": len(dates), "first_date": min(dates).isoformat(),
               "last_date": max(dates).isoformat(), "baseline_facts": {key: baseline[key] for key in metric_keys},
               "previous_receipt_sha256": parent_sha,
               "previous_result": {"parameter_audit": previous[1]["parameter_audit"], "metrics": previous[1]["metrics"],
                                   "pnl_contributions": previous[1]["signed_pnl_contributions"]} if previous else None,
               "used_values": used_values, "proposal_relpath": proposal_relpath,
               "correction_from": {"rejection": feedback, "sha256": sha(feedback_path)} if feedback else None,
               "formal_holdout_run": False}
    context_path = out / "context.json"
    write(context_path, context)
    input_sha = sha(context_path)
    pending = {"status": "awaiting_parameter_correction" if attempt else "awaiting_candidate",
               "round": number, "attempt": attempt, "context_path": str(context_path),
               "input_sha256": input_sha, "proposal_relpath": proposal_relpath, "new_replays": 0}
    proposal_path = project_file(project, proposal_relpath)
    if not proposal_path.is_file():
        return pending
    frozen_proposal = out / "proposal.original.json"
    shutil.copyfile(proposal_path, frozen_proposal)
    (out / "baseline_source.py").write_bytes(original_bytes)
    source = out / "candidate_source.py"
    parameter_audit = None
    try:
        proposal = read(frozen_proposal)
        if (not isinstance(proposal, dict)
                or set(proposal) != {"input_sha256", "hypothesis_template", "declared_change", "replacement_line"}
                or proposal["input_sha256"] != input_sha):
            raise ValueError("The proposal must use the exact context hash and all four expected fields")
        candidate = candidate_source(original_bytes, PARAMETER, proposal["replacement_line"])
        source.write_bytes(candidate)
        parameter_audit = parameter_preflight(original_bytes, source.read_bytes(), proposal, PARAMETER,
                                              ALLOWED_VALUES, used_values)
    except (ValueError, SyntaxError) as exc:
        parameter_audit = {"status": "rejected", "reason": str(exc)}
    write(out / "parameter_audit.json", parameter_audit)
    if parameter_audit["status"] != "accepted":
        rejected = out / "parameter_rejected.json"
        write(rejected, {"execution_id": EXECUTION, "round": number, "attempt": attempt,
                         "input_sha256": input_sha, "previous_receipt_sha256": parent_sha,
                         "proposal_sha256": sha(frozen_proposal), "candidate_sha256": sha(source) if source.is_file() else None,
                         "audit": parameter_audit, "candidate_engine_runs": 0})
        return {"status": "parameter_rejected" if attempt < MAX_CORRECTIONS else "corrections_exhausted",
                "round": number, "attempt": attempt, "rejection_path": str(rejected),
                "audit": parameter_audit, "new_replays": 0}

    # The source bytes outside the single integer replacement are identical.
    # The secondary AST check uses the economic engine's existing source guard.
    with zipfile.ZipFile(runtime) as archive:
        names = archive.namelist()
        if any(Path(name).is_absolute() or ".." in Path(name).parts for name in names):
            raise ValueError("Unexpected runtime package path")
        archive.extractall(out / "runtime")
    sys.path.insert(0, str(out / "runtime/scripts"))
    from research_queue import guard_candidate, run_case
    from economic_comparison import compare

    guard = guard_candidate(original, source, {"intervention": {"allowed_source_units": ["TheStrategy.params"],
                                                               "parameter_name": PARAMETER}})
    write(out / "source_guard.json", guard)
    write(out / "engine_started.json", {"execution_id": EXECUTION, "round": number, "input_sha256": input_sha})
    facts = run_case(source, cell / "inputs", out / "candidate")
    bridge = compare(cell / "baseline", out / "candidate", cell / "inputs/market.json")
    if max(arm["maximum_residual"] for arm in bridge["arms"].values()) > 1e-8:
        raise ValueError("Daily ledger does not reconcile")
    write(out / "economic_comparison.json", bridge)
    metrics = {key: {"original": baseline[key], "candidate": facts[key],
                     "delta": facts[key] - baseline[key]} for key in metric_keys}
    result = {"execution_id": EXECUTION, "round": number, "parameter_audit": parameter_audit,
              "input_sha256": input_sha, "previous_receipt_sha256": parent_sha,
              "original_source_sha256": hashes["baseline/strategy.py"], "candidate_source_sha256": sha(source),
              "metrics": metrics, "signed_pnl_contributions": bridge["pnl_contributions"],
              "candidate_engine_runs": 1, "baseline_reused_from_frozen_receipt": True,
              "formal_holdout_run": False, "scope": "One exploratory development contract; no adoption decision or out-of-sample claim"}
    inventory = ["context.json", "proposal.original.json", "baseline_source.py", "candidate_source.py", "source_guard.json",
                 "parameter_audit.json", "engine_started.json", "economic_comparison.json", "candidate/run.json", "candidate/audit.json", "candidate/facts.json",
                 "candidate/strategy.py", "candidate/feed.csv", "candidate/original_stdout.txt"]
    if rejections:
        (out / "rejections").mkdir()
        for attempt, (path, body) in enumerate(rejections):
            names = ["parameter_rejected.json", "proposal.original.json", "context.json"]
            if body["candidate_sha256"]:
                names.append("candidate_source.py")
            for name in names:
                target = f"rejections/{attempt:02d}_{name}"
                shutil.copyfile(path.parent / name, out / target)
                inventory.append(target)
    result["output_sha256"] = {name: sha(out / name) for name in inventory}
    receipt = out / "comparison_receipt.json"
    write(receipt, result)
    bundle = out / "originals.zip"
    with zipfile.ZipFile(bundle, "x", zipfile.ZIP_DEFLATED) as archive:
        for name in [*inventory, receipt.name]:
            archive.write(out / name, name)
    return {"status": "candidate_compared" if number < MAX_ROUNDS else "complete", "round": number,
            "new_replays": 1, "actual_change": parameter_audit["actual_change"], "metrics": metrics, "receipt_path": str(receipt),
            "receipt_sha256": sha(receipt), "archive_path": str(bundle), "archive_sha256": sha(bundle)}


if __name__ == "__main__":
    print("NATIVE_PARAMETER_ITERATION " + json.dumps(run(PROJECT, Path.cwd(), Path(__file__).parent / RUNTIME_NAME),
                                              ensure_ascii=False, allow_nan=False))
