# -*- coding: utf-8 -*-
"""
skill-failure-memory 构建编排
====================================================================
跑「冻结基线对照实验 + 误拒有价值变体测试」，产出：
  生产产物/数据库.parquet   —— 每轮搜索的运行明细（可追溯）
  生产产物/实验摘要.json    —— 有/无记忆对照 + 误拒测试结论
  生产产物/sample_dashboard.html —— 看板（由 render.py 生成）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = Path(__file__).resolve().parent
PROD = ROOT / "生产产物"
sys.path.insert(0, str(SCRIPTS))

import datasource as DS  # noqa: E402
import memory as M  # noqa: E402
from render import render_html  # noqa: E402


# 冻结实验参数（改这里即改基线，需同步文档）
PRIMARY_CONDITION = "趋势市"                                        # 主口径（冻结基线）
CONDITIONS = ["趋势市", "震荡市", "熊市", "全市场"]                  # 多条件稳健性验证
BUDGET = 40
ROUNDS = 50
SEED = 7

# parquet 输出列
OUTPUT_COLUMNS = [
    "build_id", "data_version", "round", "memory", "condition",
    "budget", "trials", "duplicates", "duplicate_rate",
    "discoveries", "rejected_valid_variants",
]


def _run_one_round(space, condition, budget, use_memory, rnd, seed):
    """跑单轮搜索，返回一条可入库记录。"""
    rr = M.run_search(space, condition, budget, use_memory, seed=seed + rnd)
    return {
        "build_id": DS.BUILD_ID,
        "data_version": DS.DATA_VERSION,
        "round": rnd,
        "memory": "with_memory" if use_memory else "no_memory",
        "condition": condition,
        "budget": budget,
        "trials": rr.trials,
        "duplicates": rr.duplicates,
        "duplicate_rate": rr.duplicate_rate,
        "discoveries": len(rr.discoveries),
        "rejected_valid_variants": rr.rejected_valid_variants,
    }


def build_experiment_records(space, conditions, budget, rounds, seed):
    """跑对照实验，返回 DataFrame（condition × round × memory，共 rounds×2×N条件 行）。"""
    if isinstance(conditions, str):
        conditions = [conditions]
    rows = []
    for cond in conditions:
        for rnd in range(rounds):
            rows.append(_run_one_round(space, cond, budget, False, rnd, seed))
            rows.append(_run_one_round(space, cond, budget, True, rnd, seed))
    return pd.DataFrame(rows, columns=OUTPUT_COLUMNS)


def run(config: dict | None = None):
    """主入口。config.write=False 时只计算不落盘（供 test 调用）。"""
    config = config or {}
    write = config.get("write", True)

    # 1. 版本化假设空间
    space = M.build_hypothesis_space(seed=DS.SPACE_SEED)
    DS.validate_space(space)  # 校验 id 唯一 / regime 合法等

    # 2. 对照实验（主口径 = 趋势市冻结基线；parquet 覆盖四条件稳健性）
    records = build_experiment_records(space, CONDITIONS, BUDGET, ROUNDS, SEED)
    exp = M.run_experiment(space, PRIMARY_CONDITION, BUDGET, rounds=ROUNDS, seed=SEED)
    summary = M.summarize(exp)

    # 2b. 多条件稳健性验证（同一空间/预算，换市场条件重跑）
    robustness = {}
    for cond in CONDITIONS:
        e = M.run_experiment(space, cond, BUDGET, rounds=ROUNDS, seed=SEED)
        robustness[cond] = {
            "no_memory_duplicate_rate": e["no_memory"]["duplicate_rate"],
            "with_memory_duplicate_rate": e["with_memory"]["duplicate_rate"],
            "no_memory_discoveries": e["no_memory"]["avg_discoveries"],
            "with_memory_discoveries": e["with_memory"]["avg_discoveries"],
            "discoveries_gain": round(
                e["with_memory"]["avg_discoveries"] - e["no_memory"]["avg_discoveries"], 2
            ),
        }
    gains = [robustness[c]["discoveries_gain"] for c in CONDITIONS]
    dup_nm = [robustness[c]["no_memory_duplicate_rate"] for c in CONDITIONS]
    robustness_conclusion = {
        "conditions_tested": CONDITIONS,
        "all_reduce_duplicate_to_zero": all(
            robustness[c]["with_memory_duplicate_rate"] == 0.0 for c in CONDITIONS
        ),
        "all_positive_discoveries_gain": all(g > 0 for g in gains),
        "discoveries_gain_min": round(min(gains), 2),
        "discoveries_gain_max": round(max(gains), 2),
        "duplicate_rate_no_memory_min": round(min(dup_nm), 4),
        "duplicate_rate_no_memory_max": round(max(dup_nm), 4),
    }

    # 3. 误拒有价值变体测试
    rejection = M.test_variant_rejection()

    # 4. 汇总结果
    result = {
        "summary": {
            "n_records": len(records),
            "primary_condition": PRIMARY_CONDITION,
            "conditions": CONDITIONS,
            "budget": BUDGET,
            "rounds": ROUNDS,
            "space_size": len(space),
        },
        "comparison": exp,
        "value_summary": summary,
        "robustness": robustness,
        "robustness_conclusion": robustness_conclusion,
        "variant_rejection": rejection,
        "data": records,
    }

    output_path = None
    if write:
        PROD.mkdir(parents=True, exist_ok=True)
        parquet_path = PROD / "数据库.parquet"
        records.to_parquet(parquet_path, index=False)

        json_path = PROD / "实验摘要.json"
        json_path.write_text(
            json.dumps(
                {
                    "summary": result["summary"],
                    "comparison": result["comparison"],
                    "value_summary": result["value_summary"],
                    "robustness": result["robustness"],
                    "robustness_conclusion": result["robustness_conclusion"],
                    "variant_rejection": result["variant_rejection"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        html_path = PROD / "sample_dashboard.html"
        render_html(records, result, html_path)
        output_path = str(parquet_path)

    return {**result, "output_path": output_path}


if __name__ == "__main__":
    out = run()
    print(json.dumps(out["summary"], ensure_ascii=False, indent=2))
    print(json.dumps(out["value_summary"], ensure_ascii=False, indent=2))
    print(json.dumps(out["variant_rejection"], ensure_ascii=False, indent=2))
    print("parquet:", out["output_path"])
