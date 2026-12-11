# -*- coding: utf-8 -*-
"""PandaData → 披露日历输入帧。"""

from __future__ import annotations

import os
from typing import Optional

import pandas as pd


def init_auth():
    import panda_data

    username = os.environ.get("PANDA_DATA_USERNAME") or os.environ.get("PANDA_USERNAME")
    password = os.environ.get("PANDA_DATA_PASSWORD") or os.environ.get("PANDA_PASSWORD")
    if not username or not password:
        raise EnvironmentError(
            "请设置 PANDA_DATA_USERNAME / PANDA_DATA_PASSWORD（或 PANDA_USERNAME / PANDA_PASSWORD）"
        )
    base_url = os.environ.get("PANDA_DATA_BASE_URL", "http://pandadata.pandaaiquant.com")
    try:
        panda_data.init_token(username=username, password=password, base_url=base_url)
    except TypeError:
        panda_data.init_token(username=username, password=password)
    return panda_data


def fetch_inputs(start_date: str, end_date: str, symbols: Optional[list[str]] = None) -> dict[str, pd.DataFrame]:
    """拉取披露日历 + 预告 + 快报，按披露 symbol 过滤辅助表。"""
    init_auth()
    import panda_data
    from panda_data.readers.market_reference_reader import get_stock_disclosure_date

    disc = get_stock_disclosure_date(start_date=start_date, end_date=end_date, symbol=symbols)
    if disc is None or disc.empty:
        raise RuntimeError("披露日历接口返回空数据")

    try:
        forecast_df = panda_data.get_fina_forecast(symbol=symbols)
    except Exception as exc:  # noqa: BLE001
        print(f"[disc] forecast fail: {exc}")
        forecast_df = pd.DataFrame()
    try:
        perf_df = panda_data.get_fina_performance(symbol=symbols)
    except Exception as exc:  # noqa: BLE001
        print(f"[disc] performance fail: {exc}")
        perf_df = pd.DataFrame()

    if forecast_df is None:
        forecast_df = pd.DataFrame()
    if perf_df is None:
        perf_df = pd.DataFrame()

    if not forecast_df.empty and "symbol" in forecast_df.columns:
        keep = set(disc["symbol"].astype(str))
        forecast_df = forecast_df[forecast_df["symbol"].astype(str).isin(keep)].copy()
    if not perf_df.empty and "symbol" in perf_df.columns:
        keep = set(disc["symbol"].astype(str))
        perf_df = perf_df[perf_df["symbol"].astype(str).isin(keep)].copy()

    print(f"[disc] disclosure={len(disc)} forecast={len(forecast_df)} performance={len(perf_df)}")
    return {"disclosure": disc, "forecast": forecast_df, "performance": perf_df}
