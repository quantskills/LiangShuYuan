# -*- coding: utf-8 -*-
"""
skill-failure-memory 数据源
====================================================================
提供「版本化」的假设空间与研究搜索记录。

版本化含义（对应任务"数据前提：版本化研究记录"）：
  - DATA_VERSION 锁定假设空间的构造算法与随机种子
  - 同一 DATA_VERSION 下，build_hypothesis_space() 结果逐字节一致
  - 升级假设空间构造规则时，必须递增 DATA_VERSION，不覆盖旧版本记录
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Dict, List

import pandas as pd

# 数据版本：锁定假设空间构造算法 + 种子。改构造规则必须递增。
DATA_VERSION = "failure-memory-v1"
BUILD_ID = "failure-memory-20261117"
SPACE_SEED = 42
REGIMES = ["趋势市", "震荡市", "熊市", "全市场"]


def validate_space(space) -> List[dict]:
    """校验假设空间：非空、字段齐全、id 唯一、true_result 合法。"""
    if space is None:
        raise ValueError("假设空间不能为 None")
    if not isinstance(space, (list, tuple)) or len(space) == 0:
        raise ValueError("假设空间不能为空")

    seen = set()
    out = []
    for h in space:
        d = asdict(h) if not isinstance(h, dict) else dict(h)
        missing = [k for k in ("id", "name", "regime", "true_result") if k not in d]
        if missing:
            raise ValueError(f"假设缺少必填字段: {missing}")
        if d["id"] in seen:
            raise ValueError(f"假设 id 重复: {d['id']}")
        if d["true_result"] not in ("valid", "invalid"):
            raise ValueError(f"假设 {d['id']} 的 true_result 非法: {d['true_result']}")
        if d["regime"] not in REGIMES:
            raise ValueError(f"假设 {d['id']} 的 regime 非法: {d['regime']}")
        seen.add(d["id"])
        out.append(d)
    return out


def space_to_dataframe(space: List[dict]) -> pd.DataFrame:
    """假设空间 → DataFrame（含 fail_regimes 序列化）。"""
    rows = []
    for d in space:
        rows.append({
            "id": d["id"],
            "name": d["name"],
            "regime": d["regime"],
            "true_result": d["true_result"],
            "fail_regimes": ",".join(d.get("fail_regimes", [])) or "",
        })
    return pd.DataFrame(rows)


def load_space_from_dataframe(df: pd.DataFrame) -> List[dict]:
    """DataFrame → 假设空间（fail_regimes 反序列化）。"""
    out = []
    for _, r in df.iterrows():
        out.append({
            "id": r["id"],
            "name": r["name"],
            "regime": r["regime"],
            "true_result": r["true_result"],
            "fail_regimes": [x for x in str(r["fail_regimes"]).split(",") if x],
        })
    return out
