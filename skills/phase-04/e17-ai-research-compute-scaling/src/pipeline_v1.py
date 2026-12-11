#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1 pipeline：冻结配置 → 分档运行 → 判分 → 成本代理 → 边际收益曲线。

用法：
  python src/pipeline_v1.py --mode pilot --out runs/pilot_v1
  python src/pipeline_v1.py --mode evo --evo-dir runs/evo/<run_id>
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, load_json, canonical
from model_adapter import run_pilot, load_evo_outputs
from cost_logger import cost_of
from metrics import build_curve, aggregate_curve

TASKS = ["T1", "T2", "T3"]
BUDGETS = ["B0", "B1", "B2", "B3", "B4"]


def collect(mode: str, task: str, budget: str, evo_dir: Path = None):
    if mode == "pilot":
        rows = run_pilot(task, budget)
        outputs = {r["item_id"]: r["raw_output"] for r in rows}
        return {"outputs": outputs, "cost": cost_of(rows), "rows": rows,
                "token_mode": "proxy", "source": "PILOT_SIMULATOR_NOT_REAL"}
    # evo: 期望文件 evo_dir/<task>_<budget>.jsonl
    f = evo_dir / f"{task}_{budget}.jsonl"
    if not f.exists():
        raise FileNotFoundError(f"缺少 EVO 真实输出文件: {f}")
    rows = load_evo_outputs(str(f))
    outputs = {r["item_id"]: r["raw_output"] for r in rows}
    return {"outputs": outputs, "cost": cost_of(rows), "rows": rows,
            "token_mode": "proxy", "source": f"EVO_REAL:{f.relative_to(ROOT)}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["pilot", "evo"], default="pilot")
    ap.add_argument("--evo-dir", default=None)
    ap.add_argument("--out", default="runs/pilot_v1")
    args = ap.parse_args()

    # 冻结校验
    import subprocess
    chk = subprocess.run([sys.executable, str(ROOT / "scripts" / "hash_freeze.py"), "check"],
                         capture_output=True, text=True)
    print(chk.stdout.strip())
    if chk.returncode != 0:
        print("[ABORT] 冻结校验失败"); sys.exit(1)

    evo_dir = ROOT / args.evo_dir if args.evo_dir else None
    curves = {}
    detail = {}
    for t in TASKS:
        runs = {}
        for b in BUDGETS:
            runs[b] = collect(args.mode, t, b, evo_dir)
        curves[t] = build_curve(t, runs)
        detail[t] = {
            b: {"cost": runs[b]["cost"], "source": runs[b]["source"]}
            for b in BUDGETS
        }

    agg = aggregate_curve(curves)
    result = {
        "version": "v1",
        "mode": args.mode,
        "source_disclaimer": ("PILOT 模拟器输出，仅验证管线逻辑，不构成研究结论。" if args.mode == "pilot"
                              else "llmx网关真实调用输出。token_mode=real(网关usage精确token)；金额未提供不编造。"),
        "frozen_model": load_json("config/study_config.json")["frozen_model"]["model_id"],
        "per_task_curves": curves,
        "aggregate_curve": agg,
        "cost_detail": detail,
    }
    outdir = ROOT / args.out
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[V1 DONE] 结果已写入 {outdir / 'result.json'}")
    print("\n== 汇总边际收益曲线 ==")
    print(f"{'档位':<5}{'准确率':>9}{'有效结论':>10}{'成本(代理)':>12}{'边际增益/百成本':>16}")
    for r in agg:
        mg = r["avg_marginal_gain_per100"]
        print(f"{r['budget']:<5}{str(r['avg_accuracy']):>9}{r['total_valid']:>10}"
              f"{r['total_cost']:>12}{'-' if mg is None else mg:>16}")


if __name__ == "__main__":
    main()
