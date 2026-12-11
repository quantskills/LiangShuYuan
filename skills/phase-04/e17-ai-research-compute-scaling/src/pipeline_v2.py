#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2 pipeline：在v1基础上加停止规则、dev/holdout验证、价值验收、期货回放边界。

多重复稳健化：pilot下对每档跑 N_SEEDS 次不同种子，边际增益取均值CI，
避免v1观察到的单次随机波动误导停止判定。EVO实跑时每个seed对应一组真实重复调用。

dev/holdout（v1.1修订，P1-3）：
- 停止档位 theta 在 dev 子集曲线上确定；
- holdout 子集曲线做一次性验证：dev 判出的停止档在 holdout 上边际增益同样<theta → 复现成功；
- pilot 模式输出是模拟器产物，不构成真实 holdout 证据，holdout_ok 强制 False（不再硬编码 True）。
"""
import argparse
import copy
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, load_json
from model_adapter import run_pilot, load_evo_outputs
from cost_logger import cost_of
from metrics import build_curve, aggregate_curve, filter_by_split
from stopping import decide_stop, mean_ci, THETA
from value import assess
from futures_replay import save_boundary

TASKS = ["T1", "T2", "T3"]
BUDGETS = ["B0", "B1", "B2", "B3", "B4"]
N_SEEDS = 6


def one_seed(mode, task, budget, seed, evo_dir):
    if mode == "pilot":
        rows = run_pilot(task, budget, seed=seed)
    else:
        f = evo_dir / f"{task}_{budget}_s{seed}.jsonl"
        alt = evo_dir / f"{task}_{budget}.jsonl"
        src = f if f.exists() else alt
        if not src.exists():
            return None
        rows = load_evo_outputs(str(src))
    return {"outputs": {r["item_id"]: r["raw_output"] for r in rows},
            "cost": cost_of(rows)}


def aggregate_repeats(rep_curves):
    """把多重复的汇总曲线压成一条稳健曲线：成本/准确率取均值，边际增益取均值CI的mean。"""
    ci_by_budget = {}
    for i, b in enumerate(BUDGETS):
        vals = [rc[i]["avg_marginal_gain_per100"] for rc in rep_curves
                if i < len(rc) and i > 0]
        ci_by_budget[b] = mean_ci(vals)

    main_curve = copy.deepcopy(rep_curves[0])
    for i, b in enumerate(BUDGETS):
        costs = [rc[i]["total_cost"] for rc in rep_curves if i < len(rc)]
        accs = [rc[i]["avg_accuracy"] for rc in rep_curves
                if i < len(rc) and rc[i]["avg_accuracy"] is not None]
        if i < len(main_curve):
            main_curve[i]["total_cost"] = round(sum(costs) / len(costs), 3)
            if accs:
                main_curve[i]["avg_accuracy"] = round(sum(accs) / len(accs), 4)
            if i > 0:
                main_curve[i]["avg_marginal_gain_per100"] = ci_by_budget[b]["mean"]
    return main_curve, ci_by_budget


def build_split_curves(mode, evo_dir):
    """在 dev / holdout 子集上分别构建多重复聚合曲线（分离验证，不污染主判定）。"""
    result = {}
    for split in ("dev", "holdout"):
        rep = []
        n_seeds = N_SEEDS if mode == "pilot" else 1
        for s in range(n_seeds):
            curves = {}
            for t in TASKS:
                runs = {}
                for b in BUDGETS:
                    r = one_seed(mode, t, b, s, evo_dir)
                    if r is None:
                        break
                    sub_outputs = filter_by_split(t, r["outputs"], split)
                    if not sub_outputs:
                        break
                    # 成本按题目数比例分摊到子集（成本代理，明确标注）
                    full_n = len(r["outputs"])
                    frac = len(sub_outputs) / full_n if full_n else 0.0
                    cost = copy.deepcopy(r["cost"])
                    for k in ("primary_cost", "compute_units", "output_chars", "call_count",
                              "total_tokens", "reasoning_tokens"):
                        if cost.get(k) is not None:
                            cost[k] = round(cost[k] * frac, 3)
                    runs[b] = {"outputs": sub_outputs, "cost": cost}
                if len(runs) == len(BUDGETS):
                    curves[t] = build_curve(t, runs)
            if len(curves) == len(TASKS):
                rep.append(aggregate_curve(curves))
        if rep:
            agg_curve, _ = aggregate_repeats(rep)
            result[split] = {"curve": agg_curve, "n_repeats": len(rep)}
        else:
            result[split] = {"curve": [], "n_repeats": 0}
    return result


def evaluate_holdout(split_curves, dev_stop_budget, mode):
    """在 dev 定档后，用 holdout 曲线做一次性验证。
    返回 (holdout_ok, 细节dict)。pilot 模式强制 False。"""
    dev = split_curves.get("dev", {})
    hold = split_curves.get("holdout", {})
    detail = {
        "dev_n_repeats": dev.get("n_repeats", 0),
        "holdout_n_repeats": hold.get("n_repeats", 0),
        "dev_stop_budget": dev_stop_budget,
        "method": "theta在dev曲线定档，holdout曲线检查该档边际增益是否同样低于theta（一次性，不调参）",
    }
    if mode == "pilot":
        detail["holdout_ok"] = False
        detail["reason"] = "pilot为确定性模拟器，模型输出非真实，不构成holdout验证证据；真实结论须用EVO实跑输出"
        return False, detail
    hcurve = hold.get("curve", [])
    if not hcurve:
        detail["holdout_ok"] = False
        detail["reason"] = "holdout曲线为空，无法验证"
        return False, detail
    # 找 dev 停止档在 holdout 曲线上的边际增益；该档及之后若均<theta → 复现
    by_b = {r["budget"]: r for r in hcurve}
    if dev_stop_budget not in by_b:
        detail["holdout_ok"] = False
        detail["reason"] = f"holdout曲线缺少停止档 {dev_stop_budget}"
        return False, detail
    stop_val = by_b[dev_stop_budget]["avg_marginal_gain_per100"]
    idx = BUDGETS.index(dev_stop_budget)
    # 基线档B0无边际增益(None)，不应纳入"停止档及之后"的边际检验；
    # 若停止档就是B0，则检验其后的B1..B4边际增益是否均<theta。
    after_all = [by_b[b]["avg_marginal_gain_per100"] for b in BUDGETS[idx:] if b in by_b]
    after = [v for v in after_all if v is not None]
    ok = bool(after) and all(v < THETA for v in after)
    detail["holdout_ok"] = ok
    detail["holdout_marginal_at_stop"] = stop_val
    detail["holdout_marginal_from_stop_onward"] = after
    detail["holdout_marginal_all_including_baseline"] = after_all
    detail["reason"] = ("停止档在holdout上复现（边际增益持续低于theta）" if ok
                        else "停止档在holdout上未复现（边际增益反弹或样本不足）")
    return ok, detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["pilot", "evo"], default="pilot")
    ap.add_argument("--evo-dir", default=None)
    ap.add_argument("--out", default="runs/pilot_v2")
    args = ap.parse_args()

    chk = subprocess.run([sys.executable, str(ROOT / "scripts" / "hash_freeze.py"), "check"],
                         capture_output=True, text=True)
    if chk.returncode != 0:
        print("[ABORT] 冻结校验失败\n" + chk.stdout); sys.exit(1)

    evo_dir = ROOT / args.evo_dir if args.evo_dir else None

    # ---- 主判定曲线（全题，多重复稳健化）----
    # pilot: N_SEEDS 个确定性种子；evo真实: 每档一组真实运行，不虚构重复
    n_seeds = N_SEEDS if args.mode == "pilot" else 1
    rep_curves = []
    for s in range(n_seeds):
        curves = {}
        for t in TASKS:
            runs = {}
            for b in BUDGETS:
                r = one_seed(args.mode, t, b, s, evo_dir)
                if r is None:
                    break
                runs[b] = r
            if len(runs) == len(BUDGETS):
                curves[t] = build_curve(t, runs)
        if len(curves) == len(TASKS):
            rep_curves.append(aggregate_curve(curves))
    if not rep_curves:
        print("[ABORT] 无有效重复数据"); sys.exit(1)

    main_curve, ci_by_budget = aggregate_repeats(rep_curves)
    stop = decide_stop(main_curve)

    # ---- dev/holdout 分离验证（P1-3）----
    split_curves = build_split_curves(args.mode, evo_dir)
    dev_curve = split_curves.get("dev", {}).get("curve", [])
    dev_stop = decide_stop(dev_curve)["stop_budget"] if dev_curve else stop["stop_budget"]
    holdout_ok, holdout_detail = evaluate_holdout(split_curves, dev_stop, args.mode)

    decision_impact = {
        "changed_decision": stop["cost_saved_pct"] is not None and stop["cost_saved_pct"] > 5,
        "what": f"从'全程加到B4'改为'到{stop['stop_budget']}档停止'",
        "cost_saved_pct": stop["cost_saved_pct"],
    }
    value = assess(stop, holdout_ok=holdout_ok, decision_impact=decision_impact,
                   replay_boundary_declared=True)
    rp = save_boundary(str(ROOT / args.out / "replay_boundary.json"), main_curve, stop)

    result = {
        "version": "v2",
        "config_version": load_json("config/study_config.json")["version"],
        "mode": args.mode,
        "source_disclaimer": ("PILOT模拟器，数字仅验证管线与停止规则逻辑，不构成研究结论；token_mode=proxy，不宣称精确token回报。" if args.mode == "pilot"
                              else "PandaAI llmx网关真实调用(DeepSeek-V4-Pro)，被测模型输出真实；token_mode=real，token为网关usage精确值；费用金额网关未提供，以真实token/耗时/调用轮数表征，不宣称未提供的金额。"),
        "n_repeats": len(rep_curves),
        "main_aggregate_curve": main_curve,
        "marginal_gain_ci": ci_by_budget,
        "stopping_decision": stop,
        "dev_holdout_validation": {
            "dev_curve": dev_curve,
            "holdout_curve": split_curves.get("holdout", {}).get("curve", []),
            "detail": holdout_detail,
        },
        "value_acceptance": value,
        "futures_replay": rp,
    }
    outdir = ROOT / args.out
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n[V2 DONE] -> {outdir/'result.json'}")
    print(f"停止档位: {stop['stop_budget']} | 节省成本: {stop['cost_saved_pct']}% | 准确率代价: {stop['accuracy_given_up']}")
    print(f"dev定档: {dev_stop} | holdout_ok: {holdout_ok} ({holdout_detail['reason']})")
    print(f"V建议: {value['V_suggested']} | 物有所值: {stop['worth_it']}")
    print("\n边际增益均值(多重复):")
    for b in BUDGETS:
        ci = ci_by_budget[b]
        print(f"  {b}: mean={ci['mean']} CI=[{ci['ci_low']},{ci['ci_high']}] n={ci['n']}")


if __name__ == "__main__":
    main()
