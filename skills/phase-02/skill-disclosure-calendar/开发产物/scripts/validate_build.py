# -*- coding: utf-8 -*-
"""生产产物验收：schema / 主键 / 状态枚举。"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from calendar_logic import BUILD_ID, DATA_VERSION, OUTPUT_COLUMNS  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PQ = ROOT / "生产产物" / "数据库.parquet"

ALLOWED_DISC = {"on_time", "delayed", "rescheduled", "unknown"}
ALLOWED_CONS = {
    "no_forecast_no_performance",
    "forecast_only",
    "performance_only",
    "within_range",
    "outside_range",
    "plan_within",
    "plan_deviation",
    "forecast_range_missing",
    "actual_missing",
}
ALLOWED_RESULT = {"normal", "attention", "watch"}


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
        raise SystemExit("data_version 不一致")
    bad_d = set(df["disclosure_status"]) - ALLOWED_DISC
    bad_c = set(df["consistency_status"]) - ALLOWED_CONS
    bad_r = set(df["result_value"]) - ALLOWED_RESULT
    if bad_d or bad_c or bad_r:
        raise SystemExit(f"非法枚举 disc={bad_d} cons={bad_c} result={bad_r}")
    print(
        f"OK validate_build rows={len(df)} symbols={df['symbol'].nunique()} "
        f"attention={(df['result_value']=='attention').sum()}"
    )


if __name__ == "__main__":
    main()
