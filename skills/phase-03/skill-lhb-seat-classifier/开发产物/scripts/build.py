# -*- coding: utf-8 -*-
"""
龙虎榜席位性质识别 + 策略回测 —— BUILD 主入口
================================================
run / validate_input / main。
核心逻辑见 signal_logic.py；回测见 backtest.py；拉数见 datasource.py。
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

import backtest as BT  # noqa: E402
import datasource as DS  # noqa: E402
import signal_logic as SL  # noqa: E402
from render import render_html, render_backtest_html  # noqa: E402

BUILD_ID = SL.BUILD_ID
BUILD_NAME = SL.BUILD_NAME
DATA_VERSION = SL.DATA_VERSION
OUTPUT_COLUMNS = SL.OUTPUT_COLUMNS
REQUIRED_RAW_COLUMNS = SL.REQUIRED_RAW_COLUMNS

DELIVERY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = DELIVERY_ROOT / "生产产物" / "数据库.parquet"
DEFAULT_HTML = DELIVERY_ROOT / "生产产物" / "sample_dashboard.html"
DEFAULT_BT_HTML = DELIVERY_ROOT / "生产产物" / "回测报告.html"
DEFAULT_BT_TXT = DELIVERY_ROOT / "生产产物" / "回测报告.txt"


def validate_input(input_data: Any) -> pd.DataFrame:
    """校验席位明细输入：缺字段、空数据、类型错误时抛明确异常。"""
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
    if input_data["agency"].isna().any():
        raise ValueError("agency 存在空值")
    return input_data.copy()


def _fetch_detail(start_date: str, end_date: str) -> pd.DataFrame:
    """拉取买+卖席位明细并合并。"""
    pd_api = DS.init_auth()
    buy = DS.fetch_lhb_detail(start_date, end_date, "buy", pd_api)
    sell = DS.fetch_lhb_detail(start_date, end_date, "sell", pd_api)
    return pd.concat([buy, sell], ignore_index=True)


def run(input_data: Any = None, config: Optional[dict] = None) -> dict[str, Any]:
    """
    BUILD 标准入口。

    Args:
        input_data: 可选。席位明细 DataFrame/dict（含 symbol/date/agency/b_value/s_value）。
                    若为 None，则从 PandaData 拉取龙虎榜明细。
        config:
            - start_date / end_date: 拉取日期范围（input_data 为 None 时用）
            - do_backtest: bool，是否做策略回测（默认 True，需要行情）
            - write: bool，是否落盘，默认 True
            - output_path / html_path / bt_html_path / bt_txt_path
            - update_time: 固定时间戳（测试用）

    Returns:
        dict: {result, summary, backtest, output_path}
    """
    config = config or {}
    write = config.get("write", True)
    update_time = config.get("update_time")
    do_backtest = config.get("do_backtest", True)
    output_path = Path(config["output_path"]) if config.get("output_path") else DEFAULT_OUTPUT
    html_path = Path(config["html_path"]) if config.get("html_path") else DEFAULT_HTML
    bt_html_path = Path(config["bt_html_path"]) if config.get("bt_html_path") else DEFAULT_BT_HTML
    bt_txt_path = Path(config["bt_txt_path"]) if config.get("bt_txt_path") else DEFAULT_BT_TXT

    # 1) 取数 / 校验
    if input_data is None:
        start_date = config.get("start_date") or datetime.now().strftime("%Y%m%d")
        end_date = config.get("end_date") or start_date
        raw = _fetch_detail(start_date, end_date)
    else:
        raw = validate_input(input_data)

    if raw is None or raw.empty:
        return {"result": pd.DataFrame(columns=OUTPUT_COLUMNS),
                "summary": {"n_stocks": 0}, "backtest": None, "output_path": None}

    # 2) 席位识别 + 聚合 + 标准化
    pool = SL.build_pool(raw)
    out = SL.to_standard_output(pool, update_time=update_time)
    summary = SL.summarize(out)

    # 3) 策略回测（需要行情）
    bt_result = None
    if do_backtest and not pool.empty:
        try:
            symbols = pool["symbol"].dropna().unique().tolist()
            # 行情范围：龙虎榜日期前后各留 30 天缓冲，确保 20 日未来收益可算
            dmin = pd.to_datetime(pool["date"]).min()
            dmax = pd.to_datetime(pool["date"]).max()
            px_start = (dmin - pd.Timedelta(days=40)).strftime("%Y%m%d")
            px_end = (dmax + pd.Timedelta(days=45)).strftime("%Y%m%d")
            daily = DS.fetch_daily_batched(symbols, px_start, px_end)
            if not daily.empty:
                bt_result = BT.run_backtest(pool, daily)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] 回测失败（行情拉取异常）: {str(exc)[:100]}")

    # 4) 落盘
    saved = None
    if write:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        out.to_parquet(output_path, index=False)
        render_html(out, html_path)
        if bt_result:
            render_backtest_html(bt_result, bt_html_path)
            bt_txt_path.write_text(BT.backtest_report_text(bt_result), encoding="utf-8")
        saved = str(output_path)
        print(f"[lhb-seat] 已写入: {saved} rows={len(out)}")
        print(f"[lhb-seat] HTML: {html_path}")
        if bt_result:
            print(f"[lhb-seat] 回测: {bt_html_path}")

    print(f"[lhb-seat] summary={summary}")
    return {"result": out, "summary": summary, "backtest": bt_result, "output_path": saved}


def main() -> None:
    parser = argparse.ArgumentParser(description="龙虎榜席位性质识别 + 策略回测 BUILD")
    parser.add_argument("--start", default=None, help="开始日期 YYYYMMDD")
    parser.add_argument("--end", default=None, help="结束日期 YYYYMMDD（默认=start）")
    parser.add_argument("--no-backtest", action="store_true", help="跳过策略回测")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT), help="生产 parquet 路径")
    parser.add_argument("--no-write", action="store_true", help="只计算不落盘")
    args = parser.parse_args()

    start = args.start or datetime.now().strftime("%Y%m%d")
    end = args.end or start
    run(None, config={
        "start_date": start, "end_date": end,
        "do_backtest": not args.no_backtest,
        "write": not args.no_write,
        "output_path": args.out,
    })


if __name__ == "__main__":
    main()
