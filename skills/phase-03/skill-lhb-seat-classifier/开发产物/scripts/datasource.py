# -*- coding: utf-8 -*-
"""PandaData → 龙虎榜席位明细 + 行情。

数据现实（真机实测）：
- `get_lhb_detail(symbol=None, start_date, end_date, side=buy/sell)` 可全市场拉取，
  字段：symbol / date / agency / b_value / s_value / rank / reason / side / type。
- `get_lhb_list` 龙虎榜异动股列表（上榜原因/金额/涨跌幅/换手）。
- `get_stock_daily(symbol=[...], start_date, end_date)` 日线行情，
  字段含 open/high/low/close/pre_close/limit_up/limit_down（用于计算未来收益）。

凭证一律走环境变量，绝不硬编码。
"""
from __future__ import annotations

import os
from typing import Any, Optional

import pandas as pd


def init_auth() -> Any:
    import panda_data

    username = os.environ.get("PANDA_DATA_USERNAME") or os.environ.get("PANDA_USERNAME")
    password = os.environ.get("PANDA_DATA_PASSWORD") or os.environ.get("PANDA_PASSWORD")
    if not username or not password:
        raise EnvironmentError(
            "未检测到账号密码。请先在【同一个终端】执行：\n"
            '  $env:PANDA_DATA_USERNAME="你的账号"\n'
            '  $env:PANDA_DATA_PASSWORD="你的密码"\n'
            "然后再运行脚本。"
        )
    base_url = os.environ.get("PANDA_DATA_BASE_URL")
    try:
        if base_url:
            panda_data.init_token(username=username, password=password, base_url=base_url)
        else:
            panda_data.init_token(username=username, password=password)
    except TypeError:
        panda_data.init_token(username=username, password=password)
    return panda_data


def _compact(s: Any) -> str:
    return str(s).strip().replace("-", "").replace("/", "")[:8]


def fetch_lhb_detail(start_date: str, end_date: str, side: str = "buy",
                     pd_api: Any | None = None) -> pd.DataFrame:
    """拉取龙虎榜席位明细（买/卖），返回标准列。"""
    pd_api = pd_api or init_auth()
    df = pd_api.get_lhb_detail(symbol=None, type=None,
                               start_date=_compact(start_date), end_date=_compact(end_date),
                               side=side, fields=[])
    if df is None or df.empty:
        return pd.DataFrame(columns=["symbol", "date", "agency", "b_value", "s_value",
                                     "rank", "reason", "side", "type"])
    df = df.rename(columns={"ts_code": "symbol"})
    for c in ["b_value", "s_value"]:
        df[c] = pd.to_numeric(df.get(c), errors="coerce").fillna(0.0)
    df["agency"] = df.get("agency", "").fillna("").astype(str)
    df["side"] = side
    return df


def fetch_lhb_list(start_date: str, end_date: str, pd_api: Any | None = None) -> pd.DataFrame:
    """拉取龙虎榜异动股列表。"""
    pd_api = pd_api or init_auth()
    try:
        df = pd_api.get_lhb_list(symbol="", type=None,
                                 start_date=_compact(start_date), end_date=_compact(end_date),
                                 fields=[])
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] get_lhb_list 失败: {str(exc)[:80]}")
        return pd.DataFrame()
    if df is None or df.empty:
        return pd.DataFrame()
    return df.rename(columns={"ts_code": "symbol"})


def fetch_daily(symbols: list[str], start_date: str, end_date: str,
                pd_api: Any | None = None) -> pd.DataFrame:
    """拉取日线行情（用于未来收益计算）。"""
    pd_api = pd_api or init_auth()
    if not symbols:
        return pd.DataFrame()
    df = pd_api.get_stock_daily(symbol=list(symbols),
                                start_date=_compact(start_date), end_date=_compact(end_date),
                                fields=[])
    if df is None or df.empty:
        return pd.DataFrame()
    return df


def fetch_daily_batched(symbols: list[str], start_date: str, end_date: str,
                        batch: int = 200, pd_api: Any | None = None) -> pd.DataFrame:
    """分批拉取日线，避免单次 symbol 过多。"""
    pd_api = pd_api or init_auth()
    frames = []
    for i in range(0, len(symbols), batch):
        chunk = symbols[i:i + batch]
        try:
            d = fetch_daily(chunk, start_date, end_date, pd_api)
            if d is not None and not d.empty:
                frames.append(d)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] 行情批 {i // batch} 失败: {str(exc)[:60]}")
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)
