# -*- coding: utf-8 -*-
"""披露日历核心逻辑（纯函数、零 IO）。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

import numpy as np
import pandas as pd

BUILD_ID = "DISC"
BUILD_NAME = "disclosure-calendar"
DATA_VERSION = "disclosure-calendar-v2"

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
    "end_date",
    "expected_disclosure_date",
    "actual_disclosure_date",
    "delay_days",
    "change_count",
    "disclosure_status",
    "has_forecast",
    "has_performance",
    "forecast_type",
    "consistency_status",
    "forecast_np_floor",
    "forecast_np_ceiling",
    "actual_net_profit_parent",
]

DISCLOSURE_LABELS = {
    "on_time": "准时披露",
    "delayed": "延期披露",
    "rescheduled": "改期披露",
    "unknown": "日期缺失/未知",
}
CONSISTENCY_LABELS = {
    "no_forecast_no_performance": "无预告且无快报",
    "forecast_only": "仅有业绩预告",
    "performance_only": "仅有业绩快报",
    "within_range": "实际落在预告区间",
    "outside_range": "实际偏离预告区间",
    "plan_within": "实际符合经营计划",
    "plan_deviation": "经营计划偏离",
    "forecast_range_missing": "预告区间缺失",
    "actual_missing": "实际净利润缺失",
}
RESULT_LABELS = {
    "normal": "正常",
    "attention": "需关注",
    "watch": "观察",
}


def _parse_date(v) -> pd.Timestamp:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return pd.NaT
    s = str(v).strip()
    if not s or s.lower() in {"none", "nan", "nat"}:
        return pd.NaT
    s2 = s.replace("-", "").replace("/", "")[:8]
    if len(s2) == 8 and s2.isdigit():
        return pd.to_datetime(s2, format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def _end_key(v) -> str:
    ts = _parse_date(v)
    if pd.isna(ts):
        return ""
    return ts.strftime("%Y%m%d")


def _to_float(v) -> float:
    try:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return np.nan
        return float(v)
    except Exception:  # noqa: BLE001
        return np.nan


def is_business_plan(forecast_type: Any) -> bool:
    """forecast_type 含「经营计划」时走计划口径，不得标成 earnings outside_range。"""
    if forecast_type is None or (isinstance(forecast_type, float) and pd.isna(forecast_type)):
        return False
    return "经营计划" in str(forecast_type)


def compute_change_count(row: pd.Series) -> int:
    n = 0
    for c in ("first_change_date", "second_change_date", "third_change_date"):
        if c in row and not pd.isna(_parse_date(row.get(c))):
            n += 1
    return n


def disclosure_status(delay_days: float, change_count: int) -> str:
    if pd.isna(delay_days):
        return "unknown"
    if delay_days > 0:
        return "delayed"
    if change_count > 0:
        return "rescheduled"
    return "on_time"


def _earnings_consistency(
    has_forecast: bool,
    has_performance: bool,
    floor: float,
    ceiling: float,
    actual: float,
) -> str:
    """业绩预告/快报一致性（不含经营计划重标）。"""
    if not has_forecast and not has_performance:
        return "no_forecast_no_performance"
    if has_forecast and not has_performance:
        return "forecast_only"
    if not has_forecast and has_performance:
        return "performance_only"
    if pd.isna(actual):
        return "actual_missing"
    floor_ok = not pd.isna(floor)
    ceil_ok = not pd.isna(ceiling)
    if not floor_ok and not ceil_ok:
        return "forecast_range_missing"
    # 双侧齐全：闭区间（若上下限颠倒则自动交换）
    if floor_ok and ceil_ok:
        lo, hi = (floor, ceiling) if floor <= ceiling else (ceiling, floor)
        if lo <= actual <= hi:
            return "within_range"
        return "outside_range"
    # 单边：以该侧为中心 ±10% 容忍带
    bound = floor if floor_ok else ceiling
    if abs(bound) < 1e-9:
        return "within_range" if abs(actual) < 1e-6 else "outside_range"
    if abs(actual - bound) / abs(bound) <= 0.10:
        return "within_range"
    return "outside_range"


def consistency_status(
    has_forecast: bool,
    has_performance: bool,
    floor: float,
    ceiling: float,
    actual: float,
    forecast_type: Any = None,
) -> str:
    """预告一致性；经营计划类预告映射为 plan_within / plan_deviation。"""
    base = _earnings_consistency(has_forecast, has_performance, floor, ceiling, actual)
    if is_business_plan(forecast_type):
        if base == "within_range":
            return "plan_within"
        if base == "outside_range":
            return "plan_deviation"
    return base


def result_value(disclosure_status_val: str, consistency_status_val: str) -> str:
    """综合结论：仅计划偏离且未延期 → watch（不是 attention）。"""
    if disclosure_status_val == "delayed":
        return "attention"
    if consistency_status_val == "outside_range":
        return "attention"
    if consistency_status_val == "plan_deviation":
        return "watch"
    if disclosure_status_val == "rescheduled":
        return "watch"
    return "normal"


def remap_plan_consistency(status: str, forecast_type: Any) -> str:
    """就地修正：经营计划 + outside_range/within_range → plan_*。"""
    if not is_business_plan(forecast_type):
        return status
    if status == "outside_range":
        return "plan_deviation"
    if status == "within_range":
        return "plan_within"
    return status


def recompute_result_value_row(
    disclosure_status_val: str,
    consistency_status_val: str,
    forecast_type: Any = None,
) -> str:
    """修正 parquet 时：先 remap consistency 再算 result_value。"""
    cons = remap_plan_consistency(consistency_status_val, forecast_type)
    return result_value(disclosure_status_val, cons)


def summarize(result: pd.DataFrame) -> dict[str, Any]:
    if result.empty:
        return {"n_records": 0}
    return {
        "n_records": int(len(result)),
        "n_symbols": int(result["symbol"].nunique()),
        "disclosure_status": result["disclosure_status"].value_counts().to_dict(),
        "consistency_status": result["consistency_status"].value_counts().to_dict(),
        "result_value": result["result_value"].value_counts().to_dict(),
        "data_version": DATA_VERSION,
    }


def assemble(frames: dict[str, pd.DataFrame], update_time: Optional[str] = None) -> pd.DataFrame:
    disc = frames["disclosure"].copy()
    forecast = frames.get("forecast", pd.DataFrame()).copy()
    perf = frames.get("performance", pd.DataFrame()).copy()
    now = update_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    trade_date = datetime.now().strftime("%Y-%m-%d")

    disc["end_key"] = disc["end_date"].map(_end_key)
    disc["expected_ts"] = disc["expected_disclosure_date"].map(_parse_date)
    disc["actual_ts"] = disc["actual_disclosure_date"].map(_parse_date)
    disc["delay_days"] = (disc["actual_ts"] - disc["expected_ts"]).dt.days.astype("float")
    disc["change_count"] = disc.apply(compute_change_count, axis=1)
    disc["disclosure_status"] = [
        disclosure_status(d, int(c)) for d, c in zip(disc["delay_days"], disc["change_count"])
    ]

    if not forecast.empty:
        forecast = forecast.copy()
        forecast["end_key"] = forecast["end_date"].map(_end_key)
        forecast["info_ts"] = forecast["info_date"].map(_parse_date)
        forecast = forecast.sort_values("info_ts").drop_duplicates(["symbol", "end_key"], keep="last")
        f_keep = forecast[
            [
                "symbol",
                "end_key",
                "forecast_type",
                "forecast_np_floor",
                "forecast_np_ceiling",
                "info_date",
            ]
        ].rename(columns={"info_date": "forecast_info_date"})
    else:
        f_keep = pd.DataFrame(
            columns=[
                "symbol",
                "end_key",
                "forecast_type",
                "forecast_np_floor",
                "forecast_np_ceiling",
                "forecast_info_date",
            ]
        )

    if not perf.empty:
        perf = perf.copy()
        perf["end_key"] = perf["end_date"].map(_end_key)
        perf["info_ts"] = perf["info_date"].map(_parse_date)
        perf = perf.sort_values("info_ts").drop_duplicates(["symbol", "end_key"], keep="last")
        p_keep = perf[["symbol", "end_key", "net_profit_parent", "info_date"]].rename(
            columns={"info_date": "performance_info_date", "net_profit_parent": "actual_net_profit_parent"}
        )
    else:
        p_keep = pd.DataFrame(
            columns=["symbol", "end_key", "actual_net_profit_parent", "performance_info_date"]
        )

    merged = disc.merge(f_keep, on=["symbol", "end_key"], how="left").merge(
        p_keep, on=["symbol", "end_key"], how="left"
    )
    merged["has_forecast"] = merged["forecast_info_date"].notna()
    merged["has_performance"] = merged["performance_info_date"].notna()
    merged["forecast_np_floor"] = merged["forecast_np_floor"].map(_to_float)
    merged["forecast_np_ceiling"] = merged["forecast_np_ceiling"].map(_to_float)
    merged["actual_net_profit_parent"] = merged["actual_net_profit_parent"].map(_to_float)
    merged["consistency_status"] = [
        consistency_status(bool(hf), bool(hp), fl, ce, ac, ft)
        for hf, hp, fl, ce, ac, ft in zip(
            merged["has_forecast"],
            merged["has_performance"],
            merged["forecast_np_floor"],
            merged["forecast_np_ceiling"],
            merged["actual_net_profit_parent"],
            merged["forecast_type"],
        )
    ]

    records = []
    for _, row in merged.iterrows():
        cons = row["consistency_status"]
        disc_st = row["disclosure_status"]
        value = result_value(disc_st, cons)
        payload = {
            "symbol": row.get("symbol"),
            "name": row.get("name"),
            "end_date": str(row.get("end_date")),
            "expected_disclosure_date": str(row.get("expected_disclosure_date")),
            "actual_disclosure_date": str(row.get("actual_disclosure_date")),
            "delay_days": None if pd.isna(row.get("delay_days")) else int(row.get("delay_days")),
            "change_count": int(row.get("change_count") or 0),
            "disclosure_status": disc_st,
            "consistency_status": cons,
            "forecast_type": row.get("forecast_type"),
        }
        records.append(
            {
                "trade_date": trade_date,
                "build_id": BUILD_ID,
                "build_name": BUILD_NAME,
                "target_id": f"{row.get('symbol')}::{row.get('end_key')}",
                "result_type": "calendar_audit",
                "result_value": value,
                "result_json": json.dumps(payload, ensure_ascii=False),
                "source_data_date": str(row.get("actual_disclosure_date") or row.get("expected_disclosure_date")),
                "data_version": DATA_VERSION,
                "update_time": now,
                "symbol": row.get("symbol"),
                "name": row.get("name"),
                "end_date": str(row.get("end_date")),
                "expected_disclosure_date": str(row.get("expected_disclosure_date")),
                "actual_disclosure_date": str(row.get("actual_disclosure_date")),
                "delay_days": row.get("delay_days"),
                "change_count": int(row.get("change_count") or 0),
                "disclosure_status": disc_st,
                "has_forecast": bool(row.get("has_forecast")),
                "has_performance": bool(row.get("has_performance")),
                "forecast_type": row.get("forecast_type"),
                "consistency_status": cons,
                "forecast_np_floor": row.get("forecast_np_floor"),
                "forecast_np_ceiling": row.get("forecast_np_ceiling"),
                "actual_net_profit_parent": row.get("actual_net_profit_parent"),
            }
        )
    out = pd.DataFrame.from_records(records)
    if out.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    out = out[OUTPUT_COLUMNS]
    out = out.drop_duplicates(subset=["trade_date", "build_id", "target_id", "result_type"], keep="last")
    return out.reset_index(drop=True)
