# -*- coding: utf-8 -*-
"""
skill-announcement-scoring / 公司公告利好利空打分
================================================
BUILD 入口：run / validate_input / main。
规则打分核心见 rule_score.py；数据源见 datasource.py；渲染见 render.py。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import datasource as DS  # noqa: E402
import rule_score as RS  # noqa: E402
from render import render_html  # noqa: E402

BUILD_ID = "ANN"
BUILD_NAME = "announcement-scoring"
DATA_VERSION = "announcement-scoring-v1"
RESULT_TYPE = "announcement_score"

OUTPUT_COLUMNS = [
    "trade_date",
    "build_id",
    "build_name",
    "target_id",
    "result_type",
    "result_value",
    "direction",
    "name",
    "title",
    "reason",
    "data_version",
    "update_time",
]

DELIVERY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = DELIVERY_ROOT / "生产产物" / "数据库.parquet"
DEFAULT_HTML = DELIVERY_ROOT / "生产产物" / "sample_dashboard.html"
DEFAULT_DATA = DELIVERY_ROOT / "开发产物" / "references" / "公告数据_20260919.txt"
DEFAULT_LLM_CSV = DELIVERY_ROOT / "生产产物" / "公告LLM打分表_20260919.csv"


def validate_input(input_data: Any) -> list[tuple]:
    """把公告输入规范为 [(date, code, name, title), ...] 列表。"""
    if input_data is None:
        raise ValueError("input_data 不能为 None")
    if not isinstance(input_data, list):
        raise TypeError(f"input_data 必须是 list[tuple]，收到 {type(input_data)}")
    if not input_data:
        raise ValueError("input_data 为空")
    out = []
    for item in input_data:
        if not (isinstance(item, (tuple, list)) and len(item) >= 4):
            raise ValueError(f"公告记录必须是 (date, code, name, title) 四元组，收到 {item}")
        out.append((str(item[0]), str(item[1]), str(item[2]), str(item[3])))
    return out


def run(input_data: Any = None, config: Optional[dict] = None) -> dict[str, Any]:
    """
    BUILD 标准入口。

    Args:
        input_data: 可选。公告列表 [(date, code, name, title), ...]。
                    若为 None，则读取 datasource.DEMO_ANNOUNCEMENTS 内置样例。
        config: 可选配置
            - data_path: str，公告数据文件路径（`日期|代码|名称|公告标题`）
            - output_path: str，生产 parquet 路径
            - write: bool，是否落盘，默认 True
            - update_time: str，固定时间戳（测试用）

    Returns:
        dict: {result: DataFrame, summary: dict, output_path: str|None}
    """
    config = config or {}
    write = config.get("write", True)
    update_time = config.get("update_time")
    output_path = Path(config["output_path"]) if config.get("output_path") else DEFAULT_OUTPUT
    html_path = Path(config["html_path"]) if config.get("html_path") else DEFAULT_HTML

    now = update_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if input_data is not None:
        items = validate_input(input_data)
        scored = RS.score_rows(items)
        trade_date = (items[0][0] if items else datetime.now().strftime("%Y-%m-%d"))
    elif config.get("llm_csv_path"):
        # LLM 版（生产最终口径）：直接采用 CSV 里的分数/方向/理由，不重新规则打分
        scored = DS.load_llm_scores(config["llm_csv_path"])
        trade_date = datetime.now().strftime("%Y-%m-%d")
    elif config.get("data_path"):
        items = DS.load_announcements(config["data_path"])
        scored = RS.score_rows(items)
        trade_date = (items[0][0] if items else datetime.now().strftime("%Y-%m-%d"))
    else:
        items = DS.load_announcements(None)
        scored = RS.score_rows(items)
        trade_date = (items[0][0] if items else datetime.now().strftime("%Y-%m-%d"))

    records = []
    for s in scored:
        records.append({
            "trade_date": s["date"] or trade_date,
            "build_id": BUILD_ID,
            "build_name": BUILD_NAME,
            "target_id": s["code"],
            "result_type": RESULT_TYPE,
            "result_value": s["score"],
            "direction": s["direction"],
            "name": s["name"],
            "title": s["title"],
            "reason": s["reason"],
            "data_version": DATA_VERSION,
            "update_time": now,
        })

    result = pd.DataFrame.from_records(records)
    result = result[OUTPUT_COLUMNS]

    # 主键唯一性：同日同股同标题不重复
    if result.duplicated(subset=["trade_date", "build_id", "target_id", "result_type", "title"]).any():
        raise AssertionError("生产结果主键重复")

    summary = {
        "build_id": BUILD_ID,
        "n_announcements": int(len(result)),
        "directions": result["direction"].value_counts().to_dict(),
        "mean_score": round(float(result["result_value"].mean()), 2),
        "data_version": DATA_VERSION,
    }

    saved = None
    if write:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.to_parquet(output_path, index=False)
        render_html(result, summary, html_path)
        saved = str(output_path)
        print(f"[announcement-scoring] 已写入: {saved} rows={len(result)}")
        print(f"[announcement-scoring] HTML: {html_path}")

    print(f"[announcement-scoring] summary={summary}")
    return {"result": result, "summary": summary, "output_path": saved}


def main() -> None:
    parser = argparse.ArgumentParser(description="公司公告利好利空打分 BUILD")
    parser.add_argument("--demo", action="store_true", help="使用内置规则样例")
    parser.add_argument("--llm", default=str(DEFAULT_LLM_CSV), help="LLM 版打分 CSV 路径（生产最终口径）")
    parser.add_argument("--rule-data", default=str(DEFAULT_DATA), help="规则版公告数据文件路径（日期|代码|名称|公告标题）")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT), help="生产 parquet 路径")
    parser.add_argument("--no-write", action="store_true", help="只计算不落盘")
    args = parser.parse_args()
    run(
        None,
        config={
            "llm_csv_path": None if args.demo else args.llm,
            "output_path": args.out,
            "write": not args.no_write,
        },
    )


if __name__ == "__main__":
    main()
