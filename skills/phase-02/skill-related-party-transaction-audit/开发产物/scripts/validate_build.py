# -*- coding: utf-8 -*-
"""生产产物验收：schema / 主键 / 风险枚举 / 接口口径。"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from risk import BUILD_ID, DATA_VERSION, OUTPUT_COLUMNS  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PQ = ROOT / "生产产物" / "数据库.parquet"
ALLOWED = {"high", "medium", "low"}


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
        raise SystemExit(f"data_version 不一致，期望 {DATA_VERSION}")
    bad = set(df["risk_level"]) - ALLOWED
    if bad:
        raise SystemExit(f"非法 risk_level: {bad}")
    # 必须是正式接口产出字段，不能再是重大合同字段
    legacy = {"is_related_party_transaction", "contract_party_b", "max_contract_amount"}
    if legacy & set(df.columns):
        raise SystemExit(f"仍含旧重大合同字段: {legacy & set(df.columns)}")
    if "party_name" not in df.columns or "amount_wan" not in df.columns:
        raise SystemExit("缺少正式接口字段 party_name / amount_wan")
    print(
        f"OK validate_build rows={len(df)} symbols={df['symbol'].nunique()} "
        f"risk={df['risk_level'].value_counts().to_dict()} version={DATA_VERSION} "
        f"api=get_stock_rela_party_trans"
    )


if __name__ == "__main__":
    main()
