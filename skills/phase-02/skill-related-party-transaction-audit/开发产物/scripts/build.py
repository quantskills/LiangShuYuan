# -*- coding: utf-8 -*-
"""
skill-related-party-transaction-audit / 关联交易审计
====================================================
正式数据口径：panda_data.get_stock_rela_party_trans
（源 amount 单位=万元；分级换算为人民币元）
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import datasource as DS  # noqa: E402
import render as R  # noqa: E402
from risk import DATA_VERSION, build_result, summarize  # noqa: E402

DEFAULT_START = "20240101"
DEFAULT_END = "20250630"

DELIVERY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = DELIVERY_ROOT / "生产产物" / "数据库.parquet"
DEFAULT_HTML = DELIVERY_ROOT / "生产产物" / "sample_dashboard.html"


def validate_input(input_data: Any) -> dict:
    if input_data is None:
        raise ValueError("input_data 不能为 None")
    if not isinstance(input_data, dict):
        raise TypeError(f"input_data 必须是 dict，收到 {type(input_data)}")
    if "start_date" not in input_data or "end_date" not in input_data:
        raise ValueError("input_data 必须包含 start_date / end_date")
    start, end = str(input_data["start_date"]), str(input_data["end_date"])
    if len(start) != 8 or len(end) != 8:
        raise ValueError("日期格式必须为 YYYYMMDD")
    if start > end:
        raise ValueError("start_date 不能晚于 end_date")
    return input_data


def run(input_data: Any = None, config: Optional[dict] = None) -> dict[str, Any]:
    config = config or {}
    if input_data is None:
        input_data = {
            "start_date": config.get("start_date", DEFAULT_START),
            "end_date": config.get("end_date", DEFAULT_END),
            "symbols": config.get("symbols"),
        }
    validate_input(input_data)
    write = config.get("write", True)
    output_path = Path(config["output_path"]) if config.get("output_path") else DEFAULT_OUTPUT
    html_path = Path(config["html_path"]) if config.get("html_path") else DEFAULT_HTML

    if config.get("raw_df") is not None:
        raw = DS.normalize_contracts(config["raw_df"], config.get("mode", "rela_party_trans"))
        resolved, mode = "offline", config.get("mode", "rela_party_trans")
    else:
        raw, resolved, mode = DS.fetch_related_party_contracts(
            start_date=str(input_data["start_date"]),
            end_date=str(input_data["end_date"]),
            symbols=input_data.get("symbols"),
        )

    result = build_result(raw, update_time=config.get("update_time"))
    summary = summarize(result)
    summary["api_resolved"] = resolved
    summary["api_mode"] = mode

    saved = None
    if write:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.to_parquet(output_path, index=False)
        R.render_html(result, summary, html_path)
        saved = str(output_path)
        print(f"[rpta] 已写入: {saved} rows={len(result)} version={DATA_VERSION}")
        print(f"[rpta] HTML: {html_path}")
    print(f"[rpta] summary={summary}")
    return {"result": result, "summary": summary, "output_path": saved}


def main() -> None:
    parser = argparse.ArgumentParser(description="关联交易审计 BUILD (get_stock_rela_party_trans)")
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--end", default=DEFAULT_END)
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args()
    run(
        {"start_date": args.start, "end_date": args.end, "symbols": args.symbols},
        config={"output_path": args.out, "write": not args.no_write},
    )


if __name__ == "__main__":
    main()
