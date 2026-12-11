#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1 自检：判分器 / 成本代理 / 边际曲线 / 冻结校验。零外部依赖。"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

passed = []


def check(name, cond):
    assert cond, f"[FAIL] {name}"
    passed.append(name)
    print(f"  [OK] {name}")


def main():
    print("=== V1 自检 ===")
    # 1 冻结校验
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "hash_freeze.py"), "check"],
                       capture_output=True, text=True)
    check("评价集冻结指纹一致", r.returncode == 0)

    # 2 判分器满分/零分
    from scorer import score_run
    from common import load_json
    for tid in ["T1", "T2", "T3"]:
        bank = load_json(f"data/evalset_{tid.lower()}.json")["items"]
        perfect = {}
        for it in bank:
            a = it["answer"]
            if tid == "T1":
                perfect[it["id"]] = a
            elif tid == "T2":
                perfect[it["id"]] = a if isinstance(a, str) else ", ".join(a)
            else:
                perfect[it["id"]] = "\n".join(f"{k}: {v}" for k, v in a.items())
        check(f"{tid} 满分答案判1.0", score_run(tid, perfect)["accuracy"] == 1.0)
        check(f"{tid} 空答案判0.0", score_run(tid, {it["id"]: "" for it in bank})["accuracy"] == 0.0)

    # 3 成本代理
    from cost_logger import cost_of
    rows = [{"compute_units": 2.0, "output_chars": 400, "call_count": 1, "wall_time_sec": 0.5}] * 3
    c = cost_of(rows)
    check("成本代理 primary=compute_units", c["primary_cost"] == 6.0 and c["primary_cost_source"] == "compute_units")
    # v2.0真实版：配置token_mode=real；此造数无usage字段故primary回退compute_units，但模式仍标real且带免责声明
    check("token_mode=real且带免责声明", c["token_mode"] == "real" and "不宣称" in c["token_disclaimer"])

    # 4 pilot 单调可运行
    from model_adapter import run_pilot
    for b in ["B0", "B1", "B2", "B3", "B4"]:
        rr = run_pilot("T1", b)
        check(f"{b} pilot产出{len(rr)}条", len(rr) == len(load_json("data/evalset_t1.json")["items"]))
    # pilot 确定性可复现（修复内置hash随机化后，同seed须逐字一致）
    check("pilot同seed可复现", [x["raw_output"] for x in run_pilot("T2", "B2", seed=7)] ==
          [x["raw_output"] for x in run_pilot("T2", "B2", seed=7)])

    print(f"\n[V1 SELFCHECK PASS] 共 {len(passed)} 项")


if __name__ == "__main__":
    main()
