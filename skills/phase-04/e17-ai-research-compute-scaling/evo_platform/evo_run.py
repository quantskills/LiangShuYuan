# -*- coding: utf-8 -*-
"""EVO 平台真实入口执行脚本（AI研究追加计算预算的边际收益与停止规则研究）。

用法：把本文件全文贴进 EVO forge 的 Python 代码节点并运行（纯标准库，无外部依赖）。
运行后打印 input→output 全链路，并返回 evo_platform_record 字典（可直接落盘留痕）。

⚠️ 双轨定位：
- 真实轨：DeepSeek-V4-Pro 经 llmx 网关真实调用（在本地 runs/evo_real 完成，脚本不重复调用）。
- 本脚本在平台上跑的是【代理轨·机制演示】（确定性弱推理器 + best-of-n，seed=20261118），
  用于展示边际递减 + R1/R2 双停止规则。代理值明确标注，非真实 LLM 结果。
"""
import random, json, datetime

SEED = 20261118
N_PROBLEMS, N_EASY, N_MEDIUM = 25, 8, 9
EASY_P, MEDIUM_P, HARD_P = (0.70, 0.76), (0.60, 0.66), (0.53, 0.58)
LEVELS = (1, 3, 5, 9, 17, 33)
REPS = 50
TOKENS_PER_SAMPLE, SECONDS_PER_SAMPLE, PRICE_PER_1K = 512, 1.2, 0.02
STOP_DELTA_N, STOP_STREAK, STOP_RATIO = 1, 2, 1.0
PROXY_NOTE = "代理轨·机制演示·非真实LLM结果；确定性弱推理器+best-of-n，seed=20261118，用于展示边际递减与停止规则"

def freeze_problems(seed=SEED):
    rng = random.Random(seed); out = []
    for pid in range(N_PROBLEMS):
        if pid < N_EASY: tier, lo, hi = "easy", *EASY_P
        elif pid < N_EASY + N_MEDIUM: tier, lo, hi = "medium", *MEDIUM_P
        else: tier, lo, hi = "hard", *HARD_P
        out.append({"pid": pid, "tier": tier, "p_true": round(lo + (hi-lo)*rng.random(), 4)})
    return out

def sample_correct(p, n, seed):
    rng = random.Random((seed*1000003 + p["pid"]*9176) & 0xFFFFFFFF)
    return sum(1 for _ in range(n) if rng.random() < p["p_true"])

def vote(c, n):
    w = n - c
    return "correct" if c > w else ("wrong" if c < w else "undecided")

def scan():
    probs = freeze_problems(); rows = []; pc = pw = pcost = 0.0
    for n in LEVELS:
        tc = tw = tu = 0
        for rep in range(REPS):
            for p in probs:
                v = vote(sample_correct(p, n, SEED+rep), n)
                if v == "correct": tc += 1
                elif v == "wrong": tw += 1
                else: tu += 1
        correct, wrong, undec = round(tc/REPS,2), round(tw/REPS,2), round(tu/REPS,2)
        tokens = n*TOKENS_PER_SAMPLE*N_PROBLEMS
        seconds = round(n*SECONDS_PER_SAMPLE*N_PROBLEMS,1)
        cost = round(tokens/1000*PRICE_PER_1K,4)
        new = round(correct-pc,2); err_red = round(pw-wrong,2)
        mcost = round(cost-pcost,4)
        mratio = round(new/mcost,4) if mcost>0 else float("inf")
        aratio = round(correct/cost,4) if cost>0 else float("inf")
        rows.append({"level": LEVELS.index(n)+1,"samples":n,"tokens":tokens,"seconds":seconds,
                     "cost_yuan":cost,"n_correct":correct,"n_wrong":wrong,"n_undecided":undec,
                     "new_findings":new,"error_reduction":err_red,"marginal_cost":mcost,
                     "marginal_ratio":mratio,"avg_ratio":aratio,"stop":False,"stop_rule":""})
        pc, pw, pcost = correct, wrong, cost
    return rows

def stop_rule(rows):
    r2 = next((r["level"] for r in rows if r["new_findings"]>0 and r["marginal_ratio"]<STOP_RATIO), None)
    r1 = None; streak = 0
    for r in rows:
        streak = streak+1 if r["new_findings"]<STOP_DELTA_N else 0
        if streak>=STOP_STREAK and r1 is None: r1 = r["level"]-STOP_STREAK+1; break
    earliest = min([x for x in (r1,r2) if x is not None], default=None)
    for r in rows:
        lv = r["level"]
        if earliest is not None and lv>=earliest:
            r["stop"] = True
            r["stop_rule"] = ("R1边际归零" if r1==lv else "") + ("+R2边际不划算" if r2==lv else "") or "已过停止档"
    best = 1
    for r in rows:
        if r["new_findings"]>0 and r["marginal_ratio"]>=STOP_RATIO: best = r["level"]
    ar = [r["avg_ratio"] for r in rows]
    dim = all(ar[i]>ar[i+1]-1e-9 for i in range(len(ar)-1))
    return {"r1_trigger_level":r1,"r2_trigger_level":r2,"earliest_stop_level":earliest,
            "best_level":best,"diminishing_returns":bool(dim),
            "conclusion":f"边际收益递减={'是' if dim else '否'}；R1触发={r1}，R2触发={r2}，最优停止档={best}"}

def main():
    rows = scan(); sr = stop_rule(rows)
    record = {
        "platform": "EVO forge",
        "update_time": datetime.datetime.now().astimezone().isoformat(),
        "note": PROXY_NOTE,
        "input": {"track":"proxy(机制演示,非真实)","workflow":"best-of-n 多数投票(self-consistency)",
                  "eval_set":f"{N_PROBLEMS}问题(简单{N_EASY}/中等{N_MEDIUM}/困难{N_PROBLEMS-N_EASY-N_MEDIUM})",
                  "levels":list(LEVELS),"reps":REPS,"seed":SEED,
                  "cost_model":"代理:512token/1.2s/¥0.02每1k"},
        "output": {"rows":rows,"stop_rule":sr,
                   "real_track_reference":"真实轨 DeepSeek-V4-Pro 经llmx网关真实调用,结果为B0即满分/边际恒0/可靠负结果(见本地runs/evo_real)"},
    }
    print("="*70)
    print("AI研究追加计算预算的边际收益与停止规则研究 · EVO平台执行记录（代理轨·机制演示）")
    print("="*70)
    print(f"输入: 工作流={record['input']['workflow']} | 评价集={record['input']['eval_set']} | 档位={record['input']['levels']}")
    print("-"*70)
    print(f"{'档':>2} {'n':>3} {'token':>8} {'费用¥':>9} {'正确':>6} {'新增有效':>8} {'收益/成本':>9}")
    for r in rows:
        print(f"{r['level']:>2} {r['samples']:>3} {r['tokens']:>8} {r['cost_yuan']:>9.4f} "
              f"{r['n_correct']:>6} {r['new_findings']:>8} {r['marginal_ratio']:>9.2f}")
    print("-"*70)
    print(sr["conclusion"])
    print("="*70)
    return record

if __name__ == "__main__":
    rec = main()
    with open("evo_platform_record.json","w",encoding="utf-8") as f:
        json.dump(rec,f,ensure_ascii=False,indent=2)
    print("[OK] 已落盘 evo_platform_record.json（含 input→output 留痕）")
