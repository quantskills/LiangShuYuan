#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4.1 整合：把费用折算 / 代理轨 / 案例验证注入 result.json。

不改动任何真实轨结论字段（main_aggregate_curve / stopping_decision /
dev_holdout_validation / value_acceptance / futures_replay 全部原样保留），
只新增三个证据模块，供 report.py 与 review_pack.py 读取展示。
"""
from __future__ import annotations

import json
from pathlib import Path

from cost_convert import aggregate_real_cost, PRICE_NOTE, PRICE_INPUT_PER_1K, PRICE_OUTPUT_PER_1K


def main():
    result_path = Path("runs/evo_real_v2/result.json")
    r = json.loads(result_path.read_text(encoding="utf-8"))

    # 1) 费用折算（从逐题 JSONL 真实 token 精确折算）
    cost = aggregate_real_cost(Path("runs/evo_real"))
    r["cost_yuan"] = {
        "per_budget": cost,
        "price": {"input_per_1k": PRICE_INPUT_PER_1K, "output_per_1k": PRICE_OUTPUT_PER_1K},
        "note": PRICE_NOTE + "；金额为参考单价折算，非网关账单。",
        "is_exact_token": True,
    }

    # 2) 代理轨（机制演示，非真实）
    proxy = json.loads(Path("runs/evo_real_v2/proxy_track.json").read_text(encoding="utf-8"))
    r["proxy_track"] = proxy

    # 3) 案例验证与能力边界
    cv = json.loads(Path("runs/evo_real_v2/case_validation.json").read_text(encoding="utf-8"))
    r["case_validation"] = cv

    # 版本标记
    r["version"] = "v4.1"
    r["integration_note"] = (
        "v4.1 在 v4.0 真实轨结论基础上，新增①费用折算(真实token×参考单价) "
        "②代理轨(best-of-n 边际递减+R1/R2双停止规则，明确标注非真实) "
        "③案例验证与能力边界。真实轨所有结论字段未改动。"
    )

    result_path.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[INTEGRATE v4.1] -> {result_path}")
    print(f"  费用档位: {len(cost)} | 代理轨行: {len(proxy['rows'])} | 案例任务: {len(cv['real_track']['task_checks'])}")
    print(f"  停止档(真实轨,未改): {r['stopping_decision']['stop_budget']}")


if __name__ == "__main__":
    main()
