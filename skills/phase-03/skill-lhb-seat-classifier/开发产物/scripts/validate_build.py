# -*- coding: utf-8 -*-
"""生产产物验收：schema / 主键 / 枚举 / data_version。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import signal_logic as SL  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PQ = ROOT / "生产产物" / "数据库.parquet"


def main() -> None:
    if not PQ.exists():
        raise SystemExit(f"缺少生产文件: {PQ}")
    df = pd.read_parquet(PQ)
    missing = [c for c in SL.OUTPUT_COLUMNS if c not in df.columns]
    if missing:
        raise SystemExit(f"缺列: {missing}")
    if df.empty:
        raise SystemExit("parquet 为空")
    if not df["build_id"].eq(SL.BUILD_ID).all():
        raise SystemExit("build_id 不一致")
    if not df["data_version"].eq(SL.DATA_VERSION).all():
        raise SystemExit(f"data_version 不一致（期望 {SL.DATA_VERSION}）")
    stocks = df[df["result_type"] == SL.RESULT_STOCK]
    if stocks.duplicated(subset=["trade_date", "build_id", "target_id", "result_type"]).any():
        raise SystemExit("主键 (trade_date, build_id, target_id, result_type) 重复")
    for j in df["result_json"]:
        json.loads(j)
    print(
        f"OK validate_build rows={len(df)} stocks={len(stocks)} version={SL.DATA_VERSION} "
        f"signals={stocks['signal_type'].value_counts().to_dict() if not stocks.empty else {}}"
    )


if __name__ == "__main__":
    main()
