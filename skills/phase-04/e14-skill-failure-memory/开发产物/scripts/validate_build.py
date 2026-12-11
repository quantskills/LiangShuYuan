# -*- coding: utf-8 -*-
"""skill-failure-memory 生产产物校验（schema / 主键 / 口径一致）"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
PROD = ROOT / "生产产物"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from build import OUTPUT_COLUMNS, PRIMARY_CONDITION, CONDITIONS  # noqa: E402
import datasource as DS  # noqa: E402


def main() -> int:
    errors = []

    parquet = PROD / "数据库.parquet"
    if not parquet.exists():
        print("FAIL 数据库.parquet 不存在")
        return 1

    df = pd.read_parquet(parquet)

    # 1. schema
    missing = [c for c in OUTPUT_COLUMNS if c not in df.columns]
    if missing:
        errors.append(f"缺列: {missing}")
    else:
        print("PASS schema 列齐全")

    # 2. build_id / data_version 统一
    if not df["build_id"].eq(DS.BUILD_ID).all():
        errors.append("build_id 不统一")
    else:
        print("PASS build_id 统一")
    if not df["data_version"].eq(DS.DATA_VERSION).all():
        errors.append("data_version 不统一")
    else:
        print("PASS data_version 统一")

    # 3. 主键唯一：round + memory + condition
    dup = df.duplicated(subset=["round", "memory", "condition"]).sum()
    if dup:
        errors.append(f"主键 (round,memory,condition) 重复 {dup} 条")
    else:
        print("PASS 主键 (round,memory,condition) 唯一")

    # 4. memory 枚举
    if not set(df["memory"]).issubset({"no_memory", "with_memory"}):
        errors.append(f"memory 枚举非法: {set(df['memory'])}")
    else:
        print("PASS memory 枚举合法")

    # 4b. condition 枚举（四条件全在）
    actual_conds = set(df["condition"])
    if actual_conds != set(CONDITIONS):
        errors.append(f"condition 枚举 {actual_conds} != 预期 {set(CONDITIONS)}")
    else:
        print(f"PASS condition 枚举 = {CONDITIONS}")

    # 5. 口径校验：有记忆组重复率必须为 0（记忆库语义保证）
    wm = df[df["memory"] == "with_memory"]
    if (wm["duplicate_rate"] > 0).any():
        errors.append("有记忆组出现重复率 > 0，口径异常")
    else:
        print("PASS 有记忆组重复率恒为 0")

    # 6. 行数 = rounds × 2 × N条件
    rounds = df["round"].nunique()
    expected = rounds * 2 * len(CONDITIONS)
    if len(df) != expected:
        errors.append(f"行数 {len(df)} != rounds×2×{len(CONDITIONS)} = {expected}")
    else:
        print(f"PASS 行数 {len(df)} = {rounds} rounds × 2 × {len(CONDITIONS)} 条件")

    # 7. 实验摘要 JSON 与 parquet 一致（主口径 = PRIMARY_CONDITION）
    js = PROD / "实验摘要.json"
    if js.exists():
        summary = json.loads(js.read_text(encoding="utf-8"))
        comp = summary["comparison"]
        nm = comp["no_memory"]
        # 摘要主口径重复率应与 parquet 中 PRIMARY_CONDITION 无记忆组均值一致（容差 0.05）
        df_nm = df[(df["memory"] == "no_memory") & (df["condition"] == PRIMARY_CONDITION)]["duplicate_rate"].mean()
        if abs(df_nm - nm["duplicate_rate"]) > 0.05:
            errors.append(f"摘要 no_memory.duplicate_rate={nm['duplicate_rate']} 与 parquet 主口径均值 {df_nm:.4f} 不一致")
        else:
            print("PASS 摘要 JSON 与 parquet 主口径一致")
        # 稳健性结论与 robustness 明细一致
        if "robustness_conclusion" in summary and "robustness" in summary:
            rc = summary["robustness_conclusion"]
            rob = summary["robustness"]
            all_zero = all(rob[c]["with_memory_duplicate_rate"] == 0.0 for c in CONDITIONS)
            if rc["all_reduce_duplicate_to_zero"] != all_zero:
                errors.append("robustness_conclusion.all_reduce_duplicate_to_zero 与明细不符")
            else:
                print("PASS 稳健性结论与明细一致")
        else:
            print("SKIP 摘要无 robustness 字段")
    else:
        print("SKIP 实验摘要.json 不存在")

    if errors:
        print("\nFAIL:")
        for e in errors:
            print("  -", e)
        return 1

    print("\nALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
