# -*- coding: utf-8 -*-
"""关联交易风险分级（get_stock_rela_party_trans 口径）。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Optional

import pandas as pd

BUILD_ID = "RPTA"
BUILD_NAME = "related-party-transaction-audit"
DATA_VERSION = "related-party-transaction-audit-v3"

# 阈值按**人民币元**；源 amount 为万元，已在 normalize 转为 amount_yuan
HIGH_AMOUNT_YUAN = 1e8  # 1 亿
MEDIUM_AMOUNT_YUAN = 3e7  # 3 千万

# 关系串中命中则视为控制/控股类高敏感关系
CONTROL_RELATION_PAT = re.compile(r"控股股东|实际控制人|同一控股|同一母公司")

OUTPUT_COLUMNS = [
    "trade_date",
    "build_id",
    "build_name",
    "target_id",
    "result_type",
    "result_value",
    "result_json",
    "source_data_date",
    "data_version",
    "update_time",
    "symbol",
    "name",
    "info_date",
    "tx_uid",
    "party_name",
    "relation",
    "is_control",
    "amount_wan",
    "amount_yuan",
    "currency",
    "trading_method",
    "pay_type",
    "pricing_basis",
    "introduction",
    "begin_date",
    "end_date",
    "risk_level",
    "risk_flags",
]


def effective_amount_yuan(row: pd.Series) -> tuple[float, bool]:
    """返回 (人民币元, 是否有效)。非正金额视为无效。"""
    v = row.get("amount_yuan")
    if v is None or (isinstance(v, float) and pd.isna(v)):
        # 兼容直接喂 amount_wan
        w = row.get("amount_wan", row.get("amount"))
        try:
            fw = float(w)
            if fw > 0:
                return fw * 10000.0, True
        except (TypeError, ValueError):
            return 0.0, False
        return 0.0, False
    try:
        fv = float(v)
        if fv > 0:
            return fv, True
    except (TypeError, ValueError):
        pass
    return 0.0, False


def is_control_flag(is_control: str) -> bool:
    return str(is_control or "").strip() in {"是", "1", "Y", "y", "true", "True"}


def has_control_relation(relation: str) -> bool:
    return bool(CONTROL_RELATION_PAT.search(str(relation or "")))


def classify_risk(row: pd.Series) -> tuple[str, list[str]]:
    """
    金额优先 + 控制关系加码。

    - high：金额≥1亿，或（控制关系/is_control 且金额≥3千万）
    - medium：金额≥3千万，或具名控制关系，或 is_control=是
    - low：其余有公告的关联交易
    """
    flags: list[str] = ["rela_party_trans"]
    amount, has_amount = effective_amount_yuan(row)
    relation = str(row.get("relation") or "").strip()
    ctrl = is_control_flag(str(row.get("is_control") or ""))
    ctrl_rel = has_control_relation(relation)

    if has_amount:
        if amount >= HIGH_AMOUNT_YUAN:
            flags.append("amount_ge_100m")
        elif amount >= MEDIUM_AMOUNT_YUAN:
            flags.append("amount_ge_30m")
    else:
        flags.append("amount_missing")

    if ctrl:
        flags.append("is_control")
    if ctrl_rel:
        flags.append("control_relation")
    if relation:
        flags.append("named_relation")

    method = str(row.get("trading_method") or "")
    if any(k in method for k in ("担保", "借款", "财务资助", "授信")):
        flags.append("credit_like")

    if "amount_ge_100m" in flags:
        level = "high"
    elif ctrl or ctrl_rel:
        if "amount_ge_30m" in flags or "amount_ge_100m" in flags:
            level = "high"
        else:
            level = "medium"
    elif "amount_ge_30m" in flags or "credit_like" in flags:
        level = "medium"
    else:
        level = "low"
    return level, flags


def build_result(raw: pd.DataFrame, update_time: Optional[str] = None) -> pd.DataFrame:
    now = update_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    trade_date = datetime.now().strftime("%Y-%m-%d")
    records = []
    for _, row in raw.iterrows():
        level, flags = classify_risk(row)
        amount_yuan, _ = effective_amount_yuan(row)
        amount_wan = amount_yuan / 10000.0 if amount_yuan else (
            float(row["amount_wan"]) if pd.notna(row.get("amount_wan")) else None
        )
        tx_uid = str(row.get("tx_uid") or "")
        payload = {
            "symbol": row.get("symbol"),
            "name": row.get("name"),
            "info_date": str(row.get("info_date")),
            "tx_uid": tx_uid,
            "party_name": row.get("party_name"),
            "relation": row.get("relation"),
            "is_control": row.get("is_control"),
            "amount_wan": None if amount_wan is None or (isinstance(amount_wan, float) and pd.isna(amount_wan)) else float(amount_wan),
            "amount_yuan": amount_yuan,
            "currency": row.get("currency"),
            "trading_method": row.get("trading_method"),
            "risk_level": level,
            "risk_flags": flags,
            "api": "get_stock_rela_party_trans",
        }
        records.append(
            {
                "trade_date": trade_date,
                "build_id": BUILD_ID,
                "build_name": BUILD_NAME,
                "target_id": f"{row.get('symbol')}::{tx_uid}",
                "result_type": "risk_flag",
                "result_value": level,
                "result_json": json.dumps(payload, ensure_ascii=False),
                "source_data_date": str(row.get("info_date")),
                "data_version": DATA_VERSION,
                "update_time": now,
                "symbol": row.get("symbol"),
                "name": row.get("name"),
                "info_date": str(row.get("info_date")),
                "tx_uid": tx_uid,
                "party_name": row.get("party_name"),
                "relation": row.get("relation"),
                "is_control": row.get("is_control"),
                "amount_wan": amount_wan,
                "amount_yuan": amount_yuan if amount_yuan else None,
                "currency": row.get("currency"),
                "trading_method": row.get("trading_method"),
                "pay_type": row.get("pay_type"),
                "pricing_basis": row.get("pricing_basis"),
                "introduction": row.get("introduction"),
                "begin_date": str(row.get("begin_date")),
                "end_date": str(row.get("end_date")),
                "risk_level": level,
                "risk_flags": "|".join(flags),
            }
        )
    out = pd.DataFrame.from_records(records)
    if out.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    out = out[OUTPUT_COLUMNS]
    if out.duplicated(subset=["trade_date", "build_id", "target_id", "result_type"]).any():
        out = out.drop_duplicates(subset=["trade_date", "build_id", "target_id", "result_type"], keep="last")
    return out.reset_index(drop=True)


def summarize(result: pd.DataFrame) -> dict:
    if result.empty:
        return {"n_records": 0, "n_symbols": 0, "risk_counts": {}, "data_version": DATA_VERSION}
    flags = result["risk_flags"].astype(str)
    return {
        "n_records": int(len(result)),
        "n_symbols": int(result["symbol"].nunique()),
        "risk_counts": result["risk_level"].value_counts().to_dict(),
        "n_is_control": int(flags.str.contains("is_control").sum()),
        "n_control_relation": int(flags.str.contains("control_relation").sum()),
        "n_amount_missing": int(flags.str.contains("amount_missing").sum()),
        "top_symbols": result["symbol"].value_counts().head(10).to_dict(),
        "top_relations": result["relation"].value_counts().head(8).to_dict(),
        "api": "get_stock_rela_party_trans",
        "amount_unit": "source=万元; grading=人民币元",
        "data_version": DATA_VERSION,
    }
