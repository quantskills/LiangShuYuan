# -*- coding: utf-8 -*-
"""策略放行协议生产产物验收：schema / 主键 / 判定枚举 / 冻结基线核心指标。"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import BUILD_ID, DATA_VERSION, OUTPUT_COLUMNS  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PQ = ROOT / "生产产物" / "数据库.parquet"


def main() -> None:
    if not PQ.exists():
        raise SystemExit(f"缺少生产文件: {PQ}")
    df = pd.read_parquet(PQ)
    missing = [c for c in OUTPUT_COLUMNS if c not in df.columns]
    if missing:
        raise SystemExit(f"缺列: {missing}")
    if df.empty:
        raise SystemExit("parquet 为空")
    if not df["target_id"].is_unique:
        raise SystemExit("target_id 不唯一")
    if not df["build_id"].eq(BUILD_ID).all():
        raise SystemExit("build_id 不一致")
    if not df["data_version"].eq(DATA_VERSION).all():
        raise SystemExit(f"data_version 不一致（期望 {DATA_VERSION}）")
    bad = set(df["verdict"]) - {"pass", "reject", "insufficient"}
    if bad:
        raise SystemExit(f"非法判定: {bad}")
    bad_case = set(df["case_type"]) - {"defect", "edge", "normal", "fixed", "custom"}
    if bad_case:
        raise SystemExit(f"非法案例类型: {bad_case}")

    # 冻结基线核心指标：缺陷全拒、边界缺陷全拒（零漏报）、正常全放、修复全放
    n_defect = int((df["case_type"] == "defect").sum())
    n_defect_reject = int(((df["case_type"] == "defect") & (df["verdict"] == "reject")).sum())
    if n_defect > 0 and n_defect_reject != n_defect:
        raise SystemExit(f"缺陷检出率不足: {n_defect_reject}/{n_defect}")

    n_edge = int((df["case_type"] == "edge").sum())
    n_edge_reject = int(((df["case_type"] == "edge") & (df["verdict"] == "reject")).sum())
    if n_edge > 0 and n_edge_reject != n_edge:
        raise SystemExit(f"漏报(边界缺陷误放行): {n_edge - n_edge_reject}/{n_edge}")

    n_normal = int((df["case_type"] == "normal").sum())
    n_normal_pass = int(((df["case_type"] == "normal") & (df["verdict"] == "pass")).sum())
    if n_normal > 0 and n_normal_pass != n_normal:
        raise SystemExit(f"误伤率异常: {n_normal - n_normal_pass}/{n_normal}")

    n_fixed = int((df["case_type"] == "fixed").sum())
    n_fixed_pass = int(((df["case_type"] == "fixed") & (df["verdict"] == "pass")).sum())
    if n_fixed > 0 and n_fixed_pass != n_fixed:
        raise SystemExit(f"修复复检未闭环: {n_fixed_pass}/{n_fixed}")

    print(
        f"OK validate_build rows={len(df)} version={DATA_VERSION} "
        f"verdicts={df['verdict'].value_counts().to_dict()}"
    )


if __name__ == "__main__":
    main()
