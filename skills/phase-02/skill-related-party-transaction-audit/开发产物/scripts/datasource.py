# -*- coding: utf-8 -*-
"""PandaData 拉数：正式接口 get_stock_rela_party_trans。"""

from __future__ import annotations

import hashlib
import os
from typing import Any, Optional

import pandas as pd

# 源字段（万元口径 amount）
NATIVE_COLUMNS = [
    "symbol",
    "info_date",
    "name",
    "introduction",
    "relation",
    "party_name",
    "is_control",
    "amount",
    "currency",
    "pricing_basis",
    "trading_method",
    "pay_type",
    "begin_date",
    "end_date",
]


def init_auth():
    import panda_data

    username = os.environ.get("PANDA_DATA_USERNAME") or os.environ.get("PANDA_USERNAME")
    password = os.environ.get("PANDA_DATA_PASSWORD") or os.environ.get("PANDA_PASSWORD")
    if not username or not password:
        raise EnvironmentError(
            "请设置 PANDA_DATA_USERNAME / PANDA_DATA_PASSWORD（或 PANDA_USERNAME / PANDA_PASSWORD）"
        )
    base_url = os.environ.get("PANDA_DATA_BASE_URL", "http://pandadata.pandaaiquant.com")
    try:
        panda_data.init_token(username=username, password=password, base_url=base_url)
    except TypeError:
        panda_data.init_token(username=username, password=password)
    return panda_data


def resolve_related_party_loader():
    """优先真正的关联交易接口 get_stock_rela_party_trans。"""
    import panda_data

    for name in ("get_stock_rela_party_trans", "get_stock_related_party"):
        fn = getattr(panda_data, name, None)
        if callable(fn):
            mode = "rela_party_trans" if "rela_party" in name else "native_alias"
            return fn, name, mode
    try:
        from panda_data.readers.market_reference_reader import get_stock_rela_party_trans

        return get_stock_rela_party_trans, "market_reference_reader.get_stock_rela_party_trans", "rela_party_trans"
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            "未找到 get_stock_rela_party_trans。请升级 panda_data 或确认服务端已开通该接口。"
        ) from exc


def _row_uid(row: pd.Series) -> str:
    key = "|".join(
        str(row.get(c) or "")
        for c in (
            "symbol",
            "info_date",
            "party_name",
            "relation",
            "amount",
            "trading_method",
            "introduction",
        )
    )
    return hashlib.md5(key.encode("utf-8")).hexdigest()[:12]


def normalize_rela_party_trans(df: pd.DataFrame) -> pd.DataFrame:
    """
    将 get_stock_rela_party_trans 归一化为内部表。

    金额口径：源字段 amount 为**万元** → amount_wan；amount_yuan = amount_wan * 10000。
    """
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    for c in NATIVE_COLUMNS:
        if c not in out.columns:
            out[c] = None
    out["symbol"] = out["symbol"].astype(str).str.strip()
    out["info_date"] = out["info_date"].astype(str).str.strip()
    out["name"] = out["name"].astype(str)
    out["relation"] = out["relation"].fillna("").astype(str).str.strip()
    out["party_name"] = out["party_name"].fillna("").astype(str).str.strip()
    out["is_control"] = out["is_control"].fillna("").astype(str).str.strip()
    out["currency"] = out["currency"].fillna("CNY").astype(str).str.strip()
    out["trading_method"] = out["trading_method"].fillna("").astype(str).str.strip()
    out["pay_type"] = out["pay_type"].fillna("").astype(str).str.strip()
    out["pricing_basis"] = out["pricing_basis"].fillna("").astype(str)
    out["introduction"] = out["introduction"].fillna("").astype(str)
    out["begin_date"] = out["begin_date"].astype(str)
    out["end_date"] = out["end_date"].astype(str)

    amt = pd.to_numeric(out["amount"], errors="coerce")
    out["amount_wan"] = amt
    out["amount_yuan"] = amt * 10000.0
    out["tx_uid"] = out.apply(_row_uid, axis=1)
    out = out[out["symbol"].ne("") & out["symbol"].ne("None")].copy()
    return out.reset_index(drop=True)


def normalize_contracts(df: pd.DataFrame, mode: str = "rela_party_trans") -> pd.DataFrame:
    """兼容旧调用名；正式口径只认 rela_party_trans。"""
    if mode in {"rela_party_trans", "native_alias", "offline"}:
        return normalize_rela_party_trans(df)
    raise ValueError(
        f"已废弃 mode={mode}。请使用 get_stock_rela_party_trans（mode=rela_party_trans），"
        "不再回退重大合同 material_contract。"
    )


def fetch_related_party_contracts(
    start_date: str,
    end_date: str,
    symbols: Optional[list[str]] = None,
) -> tuple[pd.DataFrame, str, str]:
    init_auth()
    fn, resolved, mode = resolve_related_party_loader()
    print(f"[rpta] 使用接口: {resolved} mode={mode}")
    kwargs: dict[str, Any] = {"start_date": start_date, "end_date": end_date}
    if symbols:
        kwargs["symbol"] = symbols
    df = fn(**kwargs)
    if df is None or getattr(df, "empty", True):
        raise RuntimeError("关联交易接口返回空数据")
    return normalize_rela_party_trans(df), resolved, mode
