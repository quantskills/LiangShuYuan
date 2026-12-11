# -*- coding: utf-8 -*-
"""席位识别 → 个股净额聚合 → 机构/游资信号（纯函数、零 IO）。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

import pandas as pd

import seat_identify as SI

BUILD_ID = "LHBS"
BUILD_NAME = "lhb-seat-classifier"
DATA_VERSION = "lhb-seat-classifier-v1"

RESULT_STOCK = "lhb_stock"
RESULT_SUMMARY = "lhb_summary"

# 必需原始列（席位明细）
REQUIRED_RAW_COLUMNS = {"symbol", "date", "agency", "b_value", "s_value"}

OUTPUT_COLUMNS = [
    "trade_date", "build_id", "build_name", "target_id", "result_type",
    "symbol", "name",
    "inst_buy", "inst_sell", "inst_net",
    "hotmoney_buy", "hotmoney_sell", "hotmoney_net",
    "north_buy", "north_sell", "north_net",
    "quant_buy", "quant_sell", "quant_net",
    "total_buy", "total_sell", "net_buy",
    "n_inst_seats", "n_hotmoney_seats", "n_known_seats",
    "top_hotmoney_seat", "hotmoney_names",
    "is_inst_signal", "is_hotmoney_signal", "signal_type",
    "result_value", "result_json", "data_version", "update_time",
]

ALLOWED_CATEGORIES = {"机构", "北向", "著名游资", "量化", "普通"}


def tag_detail(detail: pd.DataFrame) -> pd.DataFrame:
    """给席位明细加 category/seat_name/tier。"""
    if detail is None or detail.empty:
        return detail
    tags = detail["agency"].map(SI.match_seat)
    detail = detail.copy()
    detail["category"] = [t["category"] for t in tags]
    detail["seat_name"] = [t["seat_name"] for t in tags]
    detail["tier"] = [t["tier"] for t in tags]
    return detail


def _cat_net(g: pd.DataFrame, cat: str) -> tuple[float, float, float]:
    """按 category 汇总 buy/sell/net。"""
    sub = g[g["category"] == cat]
    b = float(sub["b_value"].sum())
    s = float(sub["s_value"].sum())
    return b, s, b - s


def build_pool(detail: pd.DataFrame) -> pd.DataFrame:
    """把带标签的席位明细聚合为个股级面板。

    每个 (symbol, date) 一行，含机构/游资/北向/量化/总净额 + 信号判断。
    """
    if detail is None or detail.empty:
        return pd.DataFrame()
    detail = tag_detail(detail)
    rows = []
    for (sym, dt), g in detail.groupby(["symbol", "date"], sort=False):
        inst_b, inst_s, inst_net = _cat_net(g, "机构")
        hot_b, hot_s, hot_net = _cat_net(g, "著名游资")
        north_b, north_s, north_net = _cat_net(g, "北向")
        quant_b, quant_s, quant_net = _cat_net(g, "量化")
        total_buy = float(g["b_value"].sum())
        total_sell = float(g["s_value"].sum())

        hot_seats = g[g["category"] == "著名游资"]
        hot_names = sorted(set(hot_seats["seat_name"]) - {""})
        inst_seats = g[g["category"] == "机构"]
        known = g[g["category"].isin(["机构", "北向", "著名游资", "量化"])]

        # 信号：机构净买为正 或 著名游资净买为正
        is_inst = inst_net > 0
        is_hot = hot_net > 0
        if is_inst and is_hot:
            sig = "机构+游资共振"
        elif is_inst:
            sig = "机构净买"
        elif is_hot:
            sig = "游资净买"
        else:
            sig = "无信号"

        rows.append({
            "symbol": sym, "date": dt,
            "inst_buy": inst_b, "inst_sell": inst_s, "inst_net": inst_net,
            "hotmoney_buy": hot_b, "hotmoney_sell": hot_s, "hotmoney_net": hot_net,
            "north_buy": north_b, "north_sell": north_s, "north_net": north_net,
            "quant_buy": quant_b, "quant_sell": quant_s, "quant_net": quant_net,
            "total_buy": total_buy, "total_sell": total_sell, "net_buy": total_buy - total_sell,
            "n_inst_seats": int(inst_seats["agency"].nunique()),
            "n_hotmoney_seats": int(hot_seats["agency"].nunique()),
            "n_known_seats": int(known["agency"].nunique()),
            "top_hotmoney_seat": (hot_names[0] if hot_names else ""),
            "hotmoney_names": hot_names,
            "is_inst_signal": is_inst, "is_hotmoney_signal": is_hot,
            "signal_type": sig,
        })
    return pd.DataFrame(rows)


def to_standard_output(pool: pd.DataFrame, update_time: Optional[str] = None) -> pd.DataFrame:
    """个股面板 → 标准化生产结果 + 市场汇总行。"""
    if pool is None or pool.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    df = pool.copy()
    now = update_time or datetime.now().isoformat(timespec="seconds")
    df["trade_date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df["build_id"] = BUILD_ID
    df["build_name"] = BUILD_NAME
    df["result_type"] = RESULT_STOCK
    df["target_id"] = df["symbol"].astype(str)
    df["name"] = df.get("name", "")
    df["result_value"] = df["signal_type"]

    def _row_json(r) -> str:
        return json.dumps({
            "inst_net": round(float(r["inst_net"]), 0),
            "hotmoney_net": round(float(r["hotmoney_net"]), 0),
            "north_net": round(float(r["north_net"]), 0),
            "quant_net": round(float(r["quant_net"]), 0),
            "net_buy": round(float(r["net_buy"]), 0),
            "n_inst_seats": int(r["n_inst_seats"]),
            "n_hotmoney_seats": int(r["n_hotmoney_seats"]),
            "top_hotmoney_seat": r["top_hotmoney_seat"],
            "hotmoney_names": r.get("hotmoney_names", []),
            "signal_type": r["signal_type"],
        }, ensure_ascii=False)
    df["result_json"] = df.apply(_row_json, axis=1)
    df["data_version"] = DATA_VERSION
    df["update_time"] = now
    for c in OUTPUT_COLUMNS:
        if c not in df.columns:
            df[c] = None
    out = df[OUTPUT_COLUMNS].reset_index(drop=True)

    summary = {
        "n_stocks": int(len(out)),
        "n_inst_signal": int(out["is_inst_signal"].sum()),
        "n_hotmoney_signal": int(out["is_hotmoney_signal"].sum()),
        "n_resonance": int((out["signal_type"] == "机构+游资共振").sum()),
        "inst_net_total": round(float(out["inst_net"].sum()), 0),
        "hotmoney_net_total": round(float(out["hotmoney_net"].sum()), 0),
        "seat_library": SI.library_size(),
    }
    mrow = {c: None for c in OUTPUT_COLUMNS}
    mrow.update({
        "trade_date": out["trade_date"].iloc[0] if len(out) else now[:10],
        "build_id": BUILD_ID, "build_name": BUILD_NAME,
        "target_id": "MARKET", "result_type": RESULT_SUMMARY, "symbol": "MARKET",
        "name": "龙虎榜席位识别汇总",
        "result_value": f"{summary['n_inst_signal']}机构/{summary['n_hotmoney_signal']}游资",
        "result_json": json.dumps(summary, ensure_ascii=False),
        "data_version": DATA_VERSION, "update_time": now,
    })
    mdf = pd.DataFrame([mrow]).reindex(columns=out.columns)
    return pd.concat([out, mdf], ignore_index=True)


def summarize(out: pd.DataFrame) -> dict[str, Any]:
    stocks = out[out["result_type"] == RESULT_STOCK] if not out.empty else out
    return {
        "build_id": BUILD_ID,
        "n_stocks": int(len(stocks)),
        "n_inst_signal": int(stocks["is_inst_signal"].sum()) if not stocks.empty else 0,
        "n_hotmoney_signal": int(stocks["is_hotmoney_signal"].sum()) if not stocks.empty else 0,
        "signal_counts": stocks["signal_type"].value_counts().to_dict() if not stocks.empty else {},
        "data_version": DATA_VERSION,
    }
