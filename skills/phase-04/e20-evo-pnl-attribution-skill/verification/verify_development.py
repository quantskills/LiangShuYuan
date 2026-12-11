"""Exercise the original RSI error and independently audit downloaded EVO output."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[2]).resolve()
SCRIPTS = ROOT / "evo-pnl-attribution/scripts"
RUNTIME_DIR = HERE
COHORT = ROOT / "evidence/开发_冻结原版A2511.zip"
sys.path[:0] = [str(SCRIPTS), str(RUNTIME_DIR / "runtime/scripts")]
import task2_evo_rsi_mechanism_v093 as workflow
from task2_evo_parameter_iteration_v092 import BASE
from economic_comparison import compare


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def restore_cell(project):
    project = project.resolve()
    with zipfile.ZipFile(COHORT) as archive:
        for name in archive.namelist():
            if name == "results/receipt.json" or name.startswith("results/cells/rsi_A2511_DCE/"):
                archive.extract(name, project / BASE.parent)
    return workflow.frozen_case(project)[0]


def verify_bundle(path):
    with TemporaryDirectory() as folder, zipfile.ZipFile(path) as archive:
        root = Path(folder)
        cell = restore_cell(root)
        receipt_raw = archive.read("comparison_receipt.json")
        receipt = json.loads(receipt_raw)
        assert receipt["candidate_engine_runs"] == 1 and receipt["formal_holdout_run"] is False
        assert archive.testzip() is None
        assert set(archive.namelist()) == {"comparison_receipt.json", *receipt["output_sha256"]}
        assert len(archive.namelist()) == len(set(archive.namelist()))
        for member, sha256 in receipt["output_sha256"].items():
            name = Path(member)
            assert not name.is_absolute() and ".." not in name.parts
            raw = archive.read(member)
            assert digest(raw) == sha256
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        author = workflow.read(root / "proposal.original.json")
        reviewer = workflow.read(root / "source_review.original.json")
        review_input = workflow.read(root / "source_review_input.json")
        stage = workflow.read(root / "stage.json")
        source = (root / "candidate_source.py").read_bytes()
        original = (cell / "baseline/strategy.py").read_bytes()
        assert original == (root / "baseline_source.py").read_bytes()
        assert source == (root / "candidate/strategy.py").read_bytes()
        assert source == workflow.candidate_source(original, "rsi_out", author["replacement_line"])
        assert review_input["candidate_source"] == source.decode()
        assert review_input["baseline_source"] == original.decode()
        assert review_input["candidate_sha256"] == digest(source) and review_input["baseline_sha256"] == digest(original)
        assert stage["status"] == "engine_started"
        assert author["input_sha256"] == receipt["input_sha256"] == workflow.sha(root / "context.json")
        assert author["feedback_receipt_sha256"] == receipt["previous_receipt_sha256"]
        assert reviewer["input_sha256"] == workflow.sha(root / "source_review_input.json")
        assert author["declared_change"] == receipt["actual_change"] == {
            "parameter": "rsi_out", "old_value": workflow.parameter_literal(original, "rsi_out").value,
            "new_value": workflow.parameter_literal(source, "rsi_out").value,
        }
        facts = workflow.mechanism_facts(original, source)
        assert facts == receipt["mechanism"]
        assert not workflow.claim_errors(author["exit_claims"], facts)
        assert not workflow.claim_errors(reviewer["exit_claims"], facts, cite_lines=True)
        corrections = []
        for attempt in range(receipt["attempt"]):
            prefix = f"rejection_{attempt:02d}_"
            rejection = workflow.read(root / (prefix + "stage.json"))
            assert rejection["status"] == "rejected" and rejection["candidate_engine_runs"] == 0
            assert rejection["plan_sha256"] == stage["plan_sha256"] and rejection["round"] == receipt["round"]
            for name, checksum in rejection["inputs_sha256"].items():
                assert workflow.sha(root / (prefix + name)) == checksum
            if rejection["feedback"]["role"] == "reviewer":
                failed_review = workflow.read(root / (prefix + "source_review.original.json"))
                assert failed_review["input_sha256"] == workflow.sha(root / (prefix + "source_review_input.json"))
                assert (root / (prefix + "candidate_source.py")).read_bytes() == source
                assert workflow.claim_errors(failed_review["exit_claims"], facts, cite_lines=True) == rejection["feedback"]["errors"]
                old_author = workflow.read(root / (prefix + "proposal.original.json"))
                assert {k: v for k, v in old_author.items() if k != "input_sha256"} == {
                    k: v for k, v in author.items() if k != "input_sha256"
                }
            corrections.append(rejection["feedback"])
        original_run = workflow.read(cell / "baseline/run.json")
        actual_run = workflow.read(root / "candidate/run.json")
        assert original_run["settings"] == actual_run["settings"]
        feedback = workflow.log_feedback(original_run, actual_run, facts, receipt["actual_change"], author["fill_predictions"])
        assert feedback == receipt["fill_feedback"] == workflow.read(root / "fill_feedback.json")
        economics = compare(cell / "baseline", root / "candidate", cell / "inputs/market.json")
        assert economics["pnl_contributions"] == receipt["pnl_contributions"]
        for name, field in (("baseline", "original"), ("candidate", "candidate")):
            arm = economics["arms"][name]
            assert len(arm["daily"]) == 224
            assert arm["maximum_residual"] == receipt["metrics"]["maximum_residual"][field] == 0
            assert arm["net_pnl"] == receipt["metrics"]["net_pnl"][field]
            assert len(arm["fills"]) == receipt["metrics"]["fills"][field]
            peak = original_run["settings"]["initial_capital"]
            max_drawdown = 0
            for daily in arm["daily"]:
                peak = max(peak, daily["equity"])
                max_drawdown = max(max_drawdown, peak - daily["equity"])
            assert max_drawdown == receipt["metrics"]["max_drawdown_cny"][field]
        return {"originals_recomputed": True, "replays_by_local_audit": 0, "receipt_sha256": digest(receipt_raw),
                "archive_sha256": workflow.sha(path), "rejected_attempts": corrections, "receipt": receipt}


print(json.dumps(verify_bundle(Path(sys.argv[1])), ensure_ascii=False))
