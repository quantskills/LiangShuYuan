# -*- coding: utf-8 -*-
"""公告打分生产产物验收：schema / 主键 / 方向枚举 / 分数范围 / data_version。"""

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
    if df.duplicated(subset=["trade_date", "build_id", "target_id", "result_type", "title"]).any():
        raise SystemExit("主键重复")
    if not df["build_id"].eq(BUILD_ID).all():
        raise SystemExit("build_id 不一致")
    if not df["data_version"].eq(DATA_VERSION).all():
        raise SystemExit(f"data_version 不一致（期望 {DATA_VERSION}）")
    bad = set(df["direction"]) - {"利好", "利空", "中性"}
    if bad:
        raise SystemExit(f"非法方向: {bad}")
    if not df["result_value"].between(-100, 100).all():
        raise SystemExit("result_value 超出 -100~100")
    print(
        f"OK validate_build rows={len(df)} version={DATA_VERSION} "
        f"directions={df['direction'].value_counts().to_dict()}"
    )


if __name__ == "__main__":
    main()
