#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成/校验评价集 SHA256 冻结指纹。冻结后任何 evalset 改动都会校验失败。"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL = ["data/evalset_t1.json", "data/evalset_t2.json", "data/evalset_t3.json"]
BASELINE = ROOT / "config" / "frozen_baseline.json"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    hashes = {Path(p).stem.replace("evalset_", "").upper(): sha256_file(ROOT / p) for p in EVAL}
    if mode == "write":
        cfg = json.loads(BASELINE.read_text(encoding="utf-8"))
        cfg["evalset_hashes"].update(hashes)
        cfg["evalset_hashes"]["_note"] = "SHA256 of canonical JSON file bytes. 冻结后不可变。"
        BASELINE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[WRITE] 冻结指纹已写入:")
        for k, v in hashes.items():
            print(f"  {k}: {v}")
        return 0
    # check
    cfg = json.loads(BASELINE.read_text(encoding="utf-8"))
    ok = True
    for k, v in hashes.items():
        recorded = cfg["evalset_hashes"].get(k)
        match = recorded == v
        ok &= match
        print(f"[CHECK] {k}: {'OK' if match else 'MISMATCH'}  current={v[:16]} recorded={str(recorded)[:16]}")
    if not ok:
        print("[FAIL] 评价集已被改动，冻结基线校验失败！")
        return 1
    print("[PASS] 评价集冻结校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
