# -*- coding: utf-8 -*-
"""
skill-equity-nature-mapper / 股权性质分类地图
================================================
结果型 BUILD：拉取 A 股股权性质，标准化分类后落地生产 parquet，
供 agent / Alpha 直接读取，不在查询时重复拉数重算。

作业指定接口名：get_stock_equity_nature
当前 panda_data SDK 实际函数：readers.market_reference_reader.get_equity_nature
（网关路径 /getStockEquityNatureData）
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

BUILD_ID = "ENM"
BUILD_NAME = "equity-nature-mapper"
DATA_VERSION = "equity-nature-mapper-v1"
REQUIRED_RAW_COLUMNS = {"symbol", "name", "full_name", "company_nature"}

# 原始 company_nature -> 标准化一级分类
NATURE_GROUP_MAP = {
    "中央国有企业": "国资",
    "地方国有企业": "国资",
    "国有企业": "国资",
    "国有控股": "国资",
    "民营企业": "民营",
    "公众企业": "公众",
    "外资企业": "外资",
    "外资独资": "外资",
    "中外合资": "合资",
    "集体企业": "集体",
    "其他": "其他",
    "其它": "其他",
}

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
    # 便于直接筛选的展开字段
    "symbol",
    "name",
    "full_name",
    "company_nature",
    "nature_group",
    "introduction",
]

DELIVERY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = DELIVERY_ROOT / "生产产物" / "数据库.parquet"


def _resolve_equity_nature_fn():
    """解析作业指定接口；兼容当前 SDK 未顶层导出的情况。"""
    import panda_data

    for name in ("get_stock_equity_nature", "get_equity_nature"):
        fn = getattr(panda_data, name, None)
        if callable(fn):
            return fn, name

    try:
        from panda_data.readers.market_reference_reader import get_equity_nature

        return get_equity_nature, "panda_data.readers.market_reference_reader.get_equity_nature"
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            "未找到股权性质接口。作业表写 get_stock_equity_nature，"
            "当前 SDK 需通过 market_reference_reader.get_equity_nature 调用。"
        ) from exc


def init_auth() -> Any:
    """使用环境变量初始化 PandaAI data，禁止硬编码账号密码。"""
    import panda_data

    username = os.environ.get("PANDA_DATA_USERNAME") or os.environ.get("PANDA_USERNAME")
    password = os.environ.get("PANDA_DATA_PASSWORD") or os.environ.get("PANDA_PASSWORD")
    if not username or not password:
        raise EnvironmentError(
            "未检测到账号密码。请先在【同一个终端】执行：\n"
            '  $env:PANDA_DATA_USERNAME="你的账号"\n'
            '  $env:PANDA_DATA_PASSWORD="你的密码"\n'
            "然后再运行 python scripts/build.py\n"
            "或直接运行：powershell -ExecutionPolicy Bypass -File .\\跑通演示.ps1"
        )
    panda_data.init_token(username=username, password=password)
    return panda_data


def validate_input(input_data: Any) -> pd.DataFrame:
    """缺字段、空数据、类型错误时抛出明确异常。"""
    if input_data is None:
        raise ValueError("input_data 不能为 None")
    if isinstance(input_data, dict):
        if not input_data:
            raise ValueError("input_data 字典为空")
        input_data = pd.DataFrame(input_data)
    if not isinstance(input_data, pd.DataFrame):
        raise TypeError(f"input_data 必须是 DataFrame 或 dict，收到 {type(input_data)}")
    if input_data.empty:
        raise ValueError("input_data 为空表")
    missing = REQUIRED_RAW_COLUMNS - set(input_data.columns)
    if missing:
        raise ValueError(f"input_data 缺少必要字段: {sorted(missing)}")
    if input_data["symbol"].isna().any():
        raise ValueError("symbol 存在空值")
    return input_data.copy()


def normalize_nature(raw: Any) -> tuple[str, str]:
    """返回 (标准化性质名, 一级分组)。"""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return "未知", "未知"
    text = str(raw).strip()
    if not text or text.lower() == "none":
        return "未知", "未知"
    if text == "其它":
        text = "其他"
    group = NATURE_GROUP_MAP.get(text, "其他")
    return text, group


def classify(df: pd.DataFrame, update_time: Optional[str] = None) -> pd.DataFrame:
    """将原始股权性质表标准化为生产结果表。"""
    df = validate_input(df)
    now = update_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    trade_date = datetime.now().strftime("%Y-%m-%d")

    natures = df["company_nature"].map(lambda x: normalize_nature(x))
    df = df.copy()
    df["company_nature"] = [x[0] for x in natures]
    df["nature_group"] = [x[1] for x in natures]
    if "introduction" not in df.columns:
        df["introduction"] = ""

    records = []
    for _, row in df.iterrows():
        payload = {
            "symbol": row["symbol"],
            "name": row["name"],
            "full_name": row["full_name"],
            "company_nature": row["company_nature"],
            "nature_group": row["nature_group"],
        }
        records.append(
            {
                "trade_date": trade_date,
                "build_id": BUILD_ID,
                "build_name": BUILD_NAME,
                "target_id": row["symbol"],
                "result_type": "equity_nature_map",
                "result_value": row["company_nature"],
                "result_json": json.dumps(payload, ensure_ascii=False),
                "source_data_date": trade_date,
                "data_version": DATA_VERSION,
                "update_time": now,
                "symbol": row["symbol"],
                "name": row["name"],
                "full_name": row["full_name"],
                "company_nature": row["company_nature"],
                "nature_group": row["nature_group"],
                "introduction": row.get("introduction", ""),
            }
        )

    out = pd.DataFrame.from_records(records)
    out = out[OUTPUT_COLUMNS]
    if out.duplicated(subset=["trade_date", "build_id", "target_id", "result_type"]).any():
        raise AssertionError("生产结果主键重复")
    return out.reset_index(drop=True)


def fetch_equity_nature(symbols: Optional[list[str]] = None) -> pd.DataFrame:
    """从 PandaAI data 拉取股权性质原始数据。"""
    init_auth()
    fn, resolved = _resolve_equity_nature_fn()
    print(f"[equity-nature] 使用接口: {resolved}")
    if symbols:
        df = fn(symbol=symbols)
    else:
        df = fn()
    if df is None or df.empty:
        raise RuntimeError("股权性质接口返回空数据")
    return df


def summarize(result: pd.DataFrame) -> dict[str, Any]:
    """输出分类地图摘要，便于 agent 快速理解覆盖范围。"""
    return {
        "build_id": BUILD_ID,
        "build_name": BUILD_NAME,
        "n_stocks": int(len(result)),
        "nature_counts": result["company_nature"].value_counts().to_dict(),
        "group_counts": result["nature_group"].value_counts().to_dict(),
        "data_version": DATA_VERSION,
    }


def run(input_data: Any = None, config: Optional[dict] = None) -> dict[str, Any]:
    """
    BUILD 标准入口。

    Args:
        input_data: 可选。若传入 DataFrame/dict，则不再拉数，直接分类。
                    若为 None，则从 PandaAI data 拉取全市场股权性质。
        config: 可选配置
            - symbols: list[str]，仅拉取指定股票
            - output_path: str，生产 parquet 路径
            - write: bool，是否写入 parquet，默认 True
            - update_time: str，固定时间戳（测试用）

    Returns:
        dict: {result: DataFrame, summary: dict, output_path: str|None}
    """
    config = config or {}
    symbols = config.get("symbols")
    update_time = config.get("update_time")
    write = config.get("write", True)
    output_path = Path(config["output_path"]) if config.get("output_path") else DEFAULT_OUTPUT

    if input_data is None:
        raw = fetch_equity_nature(symbols=symbols)
    else:
        raw = validate_input(input_data)
        if symbols:
            raw = raw[raw["symbol"].isin(symbols)].copy()
            if raw.empty:
                raise ValueError("按 symbols 过滤后无数据")

    result = classify(raw, update_time=update_time)
    summary = summarize(result)

    saved = None
    if write:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.to_parquet(output_path, index=False)
        saved = str(output_path)
        print(f"[equity-nature] 已写入: {saved} rows={len(result)}")

    print(f"[equity-nature] summary={summary}")
    return {"result": result, "summary": summary, "output_path": saved}


def main() -> None:
    parser = argparse.ArgumentParser(description="股权性质分类地图 BUILD")
    parser.add_argument("--symbols", nargs="*", default=None, help="可选股票代码列表")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT), help="生产 parquet 路径")
    parser.add_argument("--no-write", action="store_true", help="只计算不落盘")
    args = parser.parse_args()
    run(
        None,
        config={
            "symbols": args.symbols,
            "output_path": args.out,
            "write": not args.no_write,
        },
    )


if __name__ == "__main__":
    main()
