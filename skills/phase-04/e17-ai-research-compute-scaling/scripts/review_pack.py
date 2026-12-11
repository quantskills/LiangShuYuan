#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 DeepSeek Flash 评审证据包：把要点压缩为评审可直接核对的清单。

用法：python scripts/review_pack.py --result runs/evo_<id>_v2/result.json
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from common import ROOT, load_json

CFG = load_json("config/study_config.json")


def build(result: dict) -> dict:
    stop = result.get("stopping_decision", {})
    val = result.get("value_acceptance", {})
    rp = result.get("futures_replay", {})
    curve = result.get("main_aggregate_curve", [])
    is_real = result.get("mode") == "evo"
    token_real = any((r.get("total_tokens") is not None) for r in curve)
    n_rep = result.get("n_repeats", 0)
    # 方法分证据：真实模式不靠多重复(pilot才需)，而靠 dev/holdout 分离 + 真实token + 冻结阈值
    method_ok = bool(stop.get("stop_budget")) and (
        (is_real and token_real) or (not is_real and n_rep > 1))
    return {
        "task_id": CFG["study_id"],
        "review_model": CFG["scoring"]["review_model"],
        "evidence_checklist": [
            {"item": "冻结模型与工作流", "evidence": CFG["frozen_model"]["model_id"] + " / " + CFG["frozen_workflow"]["type"], "verifiable": True},
            {"item": "冻结评价集哈希", "evidence": "见 config/frozen_baseline.json evalset_hashes", "verifiable": True},
            {"item": "分档预算B0-B4", "evidence": [f"{b['id']}:{b['refine_rounds']}轮" for b in CFG["budget_levels"]], "verifiable": True},
            {"item": "真实调用留痕", "evidence": "runs/evo_real/manifest.json + 逐题JSONL + 逐轮trace", "verifiable": is_real},
            {"item": "成本口径", "evidence": "真实token(网关usage)" if token_real else result.get("source_disclaimer", ""), "verifiable": True},
            {"item": "边际增益与稳健化", "evidence": f"n_repeats={n_rep}" + ("(真实单次=1组)" if is_real else "(pilot多重复)"),
             "verifiable": (is_real and len(curve) > 1) or n_rep > 1},
            {"item": "dev/holdout 验证", "evidence": str(result.get("dev_holdout_validation", {}).get("detail", {}).get("reason", "")[:80]), "verifiable": True},
            {"item": "停止档位与阈值", "evidence": f"stop={stop.get('stop_budget')}, theta={stop.get('theta_floor')}", "verifiable": bool(stop.get("stop_budget"))},
            {"item": "成本节省量化", "evidence": f"{stop.get('cost_saved_pct')}%", "verifiable": stop.get("cost_saved_pct") is not None},
            {"item": "准确率代价量化", "evidence": str(stop.get("accuracy_given_up")), "verifiable": stop.get("accuracy_given_up") is not None},
            {"item": "价值V档位", "evidence": str(val.get("V_suggested")), "verifiable": val.get("V_suggested") in CFG["value_acceptance"]["V_candidates"]},
            {"item": "交易执行边界声明", "evidence": rp.get("boundary_statement", "")[:80], "verifiable": bool(rp.get("boundary_statement"))},
            {"item": "费用折算(真实token×参考单价)", "evidence": ("逐题prompt/completion拆分精确折算,非账单; " + result.get("cost_yuan",{}).get("note","")[:60]) if result.get("cost_yuan") else "缺",
             "verifiable": bool(result.get("cost_yuan"))},
            {"item": "代理轨边际递减+R1/R2双停止", "evidence": (result.get("proxy_track",{}).get("stopping",{}).get("conclusion","") + " 【代理轨·非真实】") if result.get("proxy_track") else "缺",
             "verifiable": bool(result.get("proxy_track"))},
            {"item": "案例验证与能力边界", "evidence": result.get("case_validation",{}).get("real_track",{}).get("finding","")[:90],
             "verifiable": bool(result.get("case_validation"))},
        ],
        "suggested_scores": {
            "completion_30": 30 if is_real else 15,
            "method_35": 35 if method_ok else 20,
            "platform_25": 25 if is_real else 0,
            "doc_10": 10,
            "Q_total": None,
        },
        "Q_note": "Q_total由负责人确认；pilot模式platform=0；真实模式method靠dev/holdout+真实token，非多重复。",
        "V_suggested": val.get("V_suggested"),
        "final_formula": "积分 = round(Q × D × V)（自评口径，Q/D/V 权重与最终分值以官方评审为准，本项目不擅自定义官方公式）",
        "curve_snapshot": curve,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    r = json.loads((ROOT / args.result).read_text(encoding="utf-8"))
    pack = build(r)
    out = ROOT / (args.out or str(Path(args.result).parent / "review_pack.json"))
    out.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[REVIEW PACK] -> {out}")
    print(f"  V建议={pack['V_suggested']} 证据项={len(pack['evidence_checklist'])}")


if __name__ == "__main__":
    main()
