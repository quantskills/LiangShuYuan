# -*- coding: utf-8 -*-
"""
skill-disclosure-calendar / 定期报告披露日历 & 预告一致性
========================================================
BUILD 编排：validate_input / run / CLI；逻辑见 calendar_logic，拉数见 datasource，渲染见 render。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from calendar_logic import (
    BUILD_ID,
    BUILD_NAME,
    DATA_VERSION,
    OUTPUT_COLUMNS,
    assemble,
    is_business_plan,
    recompute_result_value_row,
    remap_plan_consistency,
    summarize,
)
from datasource import fetch_inputs
from render import render_html

DELIVERY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = DELIVERY_ROOT / "生产产物" / "数据库.parquet"
DEFAULT_HTML = DELIVERY_ROOT / "生产产物" / "sample_dashboard.html"

# 兼容 test / 外部 import
__all__ = [
    "BUILD_ID",
    "BUILD_NAME",
    "DATA_VERSION",
    "OUTPUT_COLUMNS",
    "assemble",
    "summarize",
    "validate_input",
    "run",
    "patch_production_parquet",
    "consistency_status",
    "disclosure_status",
    "render_html",
]

from calendar_logic import consistency_status, disclosure_status  # noqa: E402


def validate_input(input_data: Any) -> dict:
    if input_data is None:
        raise ValueError("input_data 不能为 None")
    if not isinstance(input_data, dict):
        raise TypeError(f"input_data 必须是 dict，收到 {type(input_data)}")
    for k in ("start_date", "end_date"):
        if k not in input_data:
            raise ValueError(f"缺少字段 {k}")
    start, end = str(input_data["start_date"]), str(input_data["end_date"])
    if len(start) != 8 or len(end) != 8:
        raise ValueError("日期格式必须为 YYYYMMDD")
    if start > end:
        raise ValueError("start_date 不能晚于 end_date")
    return input_data


def patch_production_parquet(path: Optional[Path] = None, write: bool = True) -> dict[str, Any]:
    """就地修正生产 parquet：经营计划 outside_range/within_range → plan_*，并重算 result_value。"""
    pq = Path(path) if path else DEFAULT_OUTPUT
    if not pq.exists():
        return {"patched": 0, "rows": 0, "path": str(pq), "skipped": "missing"}

    df = pd.read_parquet(pq)
    n = len(df)
    patched = 0
    cons_changes = 0
    result_changes = 0

    for i, row in df.iterrows():
        ft = row.get("forecast_type")
        old_cons = row.get("consistency_status")
        new_cons = remap_plan_consistency(old_cons, ft)
        old_res = row.get("result_value")
        new_res = recompute_result_value_row(
            str(row.get("disclosure_status")),
            old_cons,
            ft,
        )
        if new_cons != old_cons:
            df.at[i, "consistency_status"] = new_cons
            cons_changes += 1
        if new_res != old_res:
            df.at[i, "result_value"] = new_res
            result_changes += 1
        if new_cons != old_cons or new_res != old_res:
            patched += 1
            payload = {}
            try:
                payload = json.loads(row.get("result_json") or "{}")
            except Exception:  # noqa: BLE001
                payload = {}
            payload["consistency_status"] = new_cons
            payload["result_value"] = new_res
            if is_business_plan(ft):
                payload["forecast_type"] = ft
            df.at[i, "result_json"] = json.dumps(payload, ensure_ascii=False)

    df["data_version"] = DATA_VERSION
    if write:
        df.to_parquet(pq, index=False)
        if pq.resolve() == DEFAULT_OUTPUT.resolve():
            summary = summarize(df)
            render_html(df, summary, DEFAULT_HTML)

    return {
        "patched": patched,
        "consistency_fixed": cons_changes,
        "result_fixed": result_changes,
        "rows": n,
        "path": str(pq),
    }


def run(input_data: Any = None, config: Optional[dict] = None) -> dict[str, Any]:
    config = config or {}
    if input_data is None:
        input_data = {
            "start_date": config.get("start_date", "20250101"),
            "end_date": config.get("end_date", "20250630"),
            "symbols": config.get("symbols"),
        }
    validate_input(input_data)
    write = config.get("write", True)
    output_path = Path(config["output_path"]) if config.get("output_path") else DEFAULT_OUTPUT
    html_path = Path(config["html_path"]) if config.get("html_path") else DEFAULT_HTML

    if config.get("frames") is not None:
        frames = config["frames"]
    else:
        frames = fetch_inputs(
            str(input_data["start_date"]),
            str(input_data["end_date"]),
            input_data.get("symbols"),
        )
    result = assemble(frames, update_time=config.get("update_time"))
    summary = summarize(result)
    saved = None
    if write:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.to_parquet(output_path, index=False)
        render_html(result, summary, html_path)
        saved = str(output_path)
        print(f"[disc] 已写入: {saved} rows={len(result)}")
        print(f"[disc] HTML: {html_path}")
    print(f"[disc] summary={summary}")
    return {"result": result, "summary": summary, "output_path": saved}


def main() -> None:
    parser = argparse.ArgumentParser(description="披露日历 BUILD")
    parser.add_argument("--start", default="20250101")
    parser.add_argument("--end", default="20250630")
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--patch-parquet", action="store_true", help="就地修正生产 parquet 经营计划口径")
    args = parser.parse_args()
    if args.patch_parquet:
        info = patch_production_parquet(Path(args.out))
        print(f"[disc] patch={info}")
        return
    run(
        {"start_date": args.start, "end_date": args.end, "symbols": args.symbols},
        config={"output_path": args.out, "write": not args.no_write},
    )


if __name__ == "__main__":
    main()
