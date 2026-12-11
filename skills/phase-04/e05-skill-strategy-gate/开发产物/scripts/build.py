# -*- coding: utf-8 -*-
"""
skill-strategy-gate / 策略放行协议
================================================
BUILD 入口：run / validate_input / main。
核心门禁见 gate.py；数据源见 datasource.py；渲染见 render.py。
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
import gate as G  # noqa: E402
from render import render_html  # noqa: E402

BUILD_ID = "SGT"
BUILD_NAME = "strategy-gate"
DATA_VERSION = "strategy-gate-v2"
RESULT_TYPE = "strategy_gate"

OUTPUT_COLUMNS = [
    "trade_date",
    "build_id",
    "build_name",
    "target_id",
    "case_type",
    "verdict",
    "n_rejects",
    "hit_rules",
    "evidence",
    "result_json",
    "data_version",
    "update_time",
]

DELIVERY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = DELIVERY_ROOT / "生产产物" / "数据库.parquet"
DEFAULT_HTML = DELIVERY_ROOT / "生产产物" / "sample_dashboard.html"


def validate_input(input_data: Any) -> list[dict]:
    """把 dict（单策略）或 list[dict]（多策略）规范为已校验策略列表。"""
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
    return [DS.validate_strategy(m) for m in items]


def run(input_data: Any = None, config: Optional[dict] = None) -> dict[str, Any]:
    """
    BUILD 标准入口。

    Args:
        input_data: 可选。dict（单策略）或 list[dict]（多策略）。
                    若为 None，则跑冻结案例集（6 缺陷 + 4 正常 + 6 修复）。
        config: 可选配置
            - output_path / html_path: 生产路径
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
        cases = DS.load_cases()
        items = []
        for case_type, s in cases:
            s = dict(s)
            s["_case_type"] = case_type
            items.append(s)
    else:
        items = validate_input(input_data)

    records = []
    for s in items:
        case_type = s.pop("_case_type", "custom")
        verdict, findings = G.gate(s)
        rejects = [f for f in findings if f["status"] == "reject"]
        insufficient = [f for f in findings if f["status"] == "insufficient"]
        hit_rules = "、".join(f["check"] for f in rejects) if rejects else ""
        if rejects:
            evidence = rejects[0]["evidence"]
        elif insufficient:
            evidence = "证据不足：" + insufficient[0]["evidence"]
        else:
            evidence = "全部通过"
        records.append({
            "trade_date": datetime.now().strftime("%Y-%m-%d"),
            "build_id": BUILD_ID,
            "build_name": BUILD_NAME,
            "target_id": s["name"],
            "case_type": case_type,
            "verdict": verdict,
            "n_rejects": len(rejects),
            "hit_rules": hit_rules,
            "evidence": evidence,
            "result_json": json.dumps(findings, ensure_ascii=False),
            "data_version": DATA_VERSION,
            "update_time": update_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })

    result = pd.DataFrame.from_records(records)
    result = result[OUTPUT_COLUMNS]

    if result.duplicated(subset=["trade_date", "build_id", "target_id", "case_type"]).any():
        raise AssertionError("生产结果主键重复（策略名重复）")

    n_defect = int((result["case_type"] == "defect").sum())
    n_defect_reject = int(((result["case_type"] == "defect") & (result["verdict"] == "reject")).sum())
    n_edge = int((result["case_type"] == "edge").sum())
    n_edge_reject = int(((result["case_type"] == "edge") & (result["verdict"] == "reject")).sum())
    n_normal = int((result["case_type"] == "normal").sum())
    n_normal_pass = int(((result["case_type"] == "normal") & (result["verdict"] == "pass")).sum())
    n_fixed = int((result["case_type"] == "fixed").sum())
    n_fixed_pass = int(((result["case_type"] == "fixed") & (result["verdict"] == "pass")).sum())

    summary = {
        "build_id": BUILD_ID,
        "n_cases": int(len(result)),
        "检出率(召回)": f"{n_defect_reject + n_edge_reject}/{n_defect + n_edge}",
        "漏报(假阴性)": f"{n_edge - n_edge_reject}/{n_edge}",
        "误伤率(误报)": f"{n_normal - n_normal_pass}/{n_normal}",
        "修复复检闭环": f"{n_fixed_pass}/{n_fixed}",
        "data_version": DATA_VERSION,
    }

    saved = None
    if write:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.to_parquet(output_path, index=False)
        render_html(result, summary, html_path)
        saved = str(output_path)
        print(f"[strategy-gate] 已写入: {saved} rows={len(result)}")
        print(f"[strategy-gate] HTML: {html_path}")

    print(f"[strategy-gate] summary={summary}")
    return {"result": result, "summary": summary, "output_path": saved}


def main() -> None:
    parser = argparse.ArgumentParser(description="策略放行协议 BUILD")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT), help="生产 parquet 路径")
    parser.add_argument("--no-write", action="store_true", help="只计算不落盘")
    args = parser.parse_args()
    run(None, config={"output_path": args.out, "write": not args.no_write})


if __name__ == "__main__":
    main()
