"""Read-only verification and ledger recomputation from the delivered EVO archives."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def unpack(source, target):
    with zipfile.ZipFile(source) as archive:
        names = archive.namelist()
        if archive.testzip() or len(names) != len(set(names)):
            raise ValueError(f"Damaged archive {source.name}")
        if any(Path(name).is_absolute() or ".." in Path(name).parts for name in names):
            raise ValueError(f"Unsafe path in {source.name}")
        archive.extractall(target)


def call(path, *args):
    result = subprocess.run([sys.executable, "-B", str(path), *map(str, args)], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr)
    return json.loads(result.stdout)


def verify():
    evidence = ROOT / "evidence"
    deployment = ROOT / "evo-pnl-attribution/deployment"
    manifest = read(ROOT / "manifest.json")
    for name, expected in manifest["files"].items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or sha(path) != expected:
            raise ValueError(f"Bundle hash differs: {name}")
    formal_zip = evidence / "保留集_EVO原件.zip"
    if sha(formal_zip) != read(evidence / "保留集_执行回执.json")["archive_sha256"]:
        raise ValueError("Formal ZIP does not match the EVO execution receipt")
    if sha(evidence / "历史错误原稿.json") != read(evidence / "本地五轮与错误回归.json")["archived_wrong_proposal_sha256"]:
        raise ValueError("Regression source changed")
    with tempfile.TemporaryDirectory(prefix="evo-pnl-verify-") as temp:
        scratch = Path(temp)
        dev = scratch / "verify_development.py"
        shutil.copyfile(ROOT / "verification/verify_development.py", dev)
        unpack(deployment / "task2_native_cohort_v090r3_runtime.zip", scratch / "runtime")
        latest = call(dev, evidence / "开发_EVO原件.zip", ROOT)
        unpack(deployment / "task2_v093_rsi49_frozen_payload.zip", scratch / "payload")
        unpack(formal_zip, scratch / "formal_comparison_EVO_original")
        formal = scratch / "verify_formal.py"
        shutil.copyfile(ROOT / "verification/verify_formal.py", formal)
        call(formal)
        summary = read(scratch / "formal_independent_audit.json")
    dev_receipt = latest["receipt"]
    assert dev_receipt["actual_change"] == {"parameter": "rsi_out", "old_value": 45.0, "new_value": 49.0}
    return {
        "manifest_files_verified": len(manifest["files"]),
        "development_pnl_delta_cny": dev_receipt["metrics"]["net_pnl"]["delta"],
        "development_source_review_rejections": len(latest["rejected_attempts"]),
        "formal_pnl_delta_cny": summary["totals"]["candidate"]["net_pnl"] - summary["totals"]["baseline"]["net_pnl"],
        "formal_decision": summary["mechanical_decision"],
        "formal_12_ledgers_zero": summary["all_12_ledgers_zero"],
        "formal_contract_days": summary["contract_days"],
        "new_market_queries": 0, "new_strategy_runs": 0,
    }


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False))
