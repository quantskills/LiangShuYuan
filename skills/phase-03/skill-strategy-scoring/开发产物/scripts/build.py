# -*- coding: utf-8 -*-
"""
skill-strategy-scoring / 策略打分
================================================
BUILD 入口：run / validate_input / main。
核心评分见 strategy_score.py；指标校验见 datasource.py；渲染见 render.py。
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
import strategy_score as SS  # noqa: E402
from render import render_html  # noqa: E402

BUILD_ID = "SSS"
BUILD_NAME = "strategy-scoring"
DATA_VERSION = "strategy-scoring-v1"
RESULT_TYPE = "strategy_score"

OUTPUT_COLUMNS = [
    "trade_date",
    "build_id",
    "build_name",
    "target_id",
    "result_type",
    "result_value",
    "rating",
    "ann_return",
    "max_drawdown",
    "sharpe",
    "win_rate",
    "t_stat",
    "p_value",
    "n_samples",
    "result_json",
    "data_version",
    "update_time",
]

DELIVERY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = DELIVERY_ROOT / "生产产物" / "数据库.parquet"
DEFAULT_HTML = DELIVERY_ROOT / "生产产物" / "sample_dashboard.html"


def validate_input(input_data: Any) -> list[dict]:
    """把 dict（单策略）或 list[dict]（多策略）规范为已校验指标列表。"""
    if input_data is None:
        raise ValueError("input_data 不能为 None")
    if isinstance(input_data, dict):
        items = [input_data]
    elif isinstance(input_data, list):
        items = input_data
    else:
        raise TypeError(f"input_data 必须是 dict 或 list[dict]，收到 {type(input_data)}")
    if not items:
        raise ValueError("input_data 为空")
    return [DS.validate_metrics(m) for m in items]


def run(input_data: Any = None, config: Optional[dict] = None) -> dict[str, Any]:
    """
    BUILD 标准入口。

    Args:
        input_data: 可选。dict（单策略）或 list[dict]（多策略）。
                    若为 None，则使用 datasource.DEMO_STRATEGIES 内置样例。
        config: 可选配置
            - output_path: str，生产 parquet 路径
            - html_path: str，HTML 看板路径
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

    if input_data is None:
        metrics_list = DS.load_demo_strategies()
    else:
        metrics_list = validate_input(input_data)

    records = []
    for m in metrics_list:
        res = SS.score_strategy(m)
        records.append({
            "trade_date": datetime.now().strftime("%Y-%m-%d"),
            "build_id": BUILD_ID,
            "build_name": BUILD_NAME,
            "target_id": m["name"],
            "result_type": RESULT_TYPE,
            "result_value": round(res["total"], 1),
            "rating": res["rating"],
            "ann_return": round(m["ann_return"], 4),
            "max_drawdown": round(m["max_drawdown"], 4),
            "sharpe": round(m["sharpe"], 4),
            "win_rate": round(m["win_rate"], 4),
            "t_stat": round(m["t_stat"], 4),
            "p_value": round(m["p_value"], 4),
            "n_samples": int(m["n_samples"]),
            "result_json": json.dumps({
                "dimensions": res["dimensions"],
                "verdict": res["verdict"],
                "diagnosis": res["diagnosis"],
            }, ensure_ascii=False),
            "data_version": DATA_VERSION,
            "update_time": update_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })

    result = pd.DataFrame.from_records(records)
    result = result[OUTPUT_COLUMNS]

    if result.duplicated(subset=["trade_date", "build_id", "target_id", "result_type"]).any():
        raise AssertionError("生产结果主键重复（策略名重复）")

    summary = {
        "build_id": BUILD_ID,
        "n_strategies": int(len(result)),
        "ratings": result["rating"].value_counts().to_dict(),
        "data_version": DATA_VERSION,
    }

    saved = None
    if write:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.to_parquet(output_path, index=False)
        render_html(result, summary, html_path)
        saved = str(output_path)
        print(f"[strategy-scoring] 已写入: {saved} rows={len(result)}")
        print(f"[strategy-scoring] HTML: {html_path}")

    print(f"[strategy-scoring] summary={summary}")
    return {"result": result, "summary": summary, "output_path": saved}


def main() -> None:
    parser = argparse.ArgumentParser(description="策略打分 BUILD")
    parser.add_argument("--demo", action="store_true", help="使用内置演示样例")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT), help="生产 parquet 路径")
    parser.add_argument("--no-write", action="store_true", help="只计算不落盘")
    args = parser.parse_args()
    run(
        None if args.demo else None,
        config={"output_path": args.out, "write": not args.no_write},
    )


if __name__ == "__main__":
    main()
