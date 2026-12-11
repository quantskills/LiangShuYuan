from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any

import pandas as pd

from core import (
    _detect_break_recovery,
    _get_env,
    _is_limit_up,
    load_env,
    validate_input,
)

# 加载 .env 文件
load_env()

FACTOR_ID = "A0501"
FACTOR_NAME = "炸板回封吃货比"

# 最小样本数阈值：用于防止薄市信号退化
MIN_SAMPLE_SIZE = 3

# 配置日志
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


def load_limit_up_break_data(date: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """拉取单日的 (日线, 分钟线)。

    date: 'YYYYMMDD' 或 'YYYY-MM-DD'，统一规整为 'YYYYMMDD' 给 panda_data。
    返回的两个 DataFrame 字段名遵循框架命名（trade_date / ts_code / ...）。
    """
    import panda_data

    username = _get_env("PANDA_DATA_USERNAME")
    password = _get_env("PANDA_DATA_PASSWORD")
    panda_data.init_token(username=username, password=password)

    date_compact = date.replace("-", "")

    trade_list = panda_data.get_trade_list(date=date_compact)
    if trade_list is None or trade_list.empty:
        raise ValueError(f"{date_compact} 当日 trade_list 为空")
    symbols = trade_list["symbol"].astype(str).unique().tolist()

    daily_raw = panda_data.get_stock_daily(
        symbol=symbols,
        start_date=date_compact,
        end_date=date_compact,
        fields=["close", "limit_up", "amount"],
    )
    if daily_raw is None or daily_raw.empty:
        raise ValueError(f"{date_compact} 当日日线数据为空")

    minute_raw = panda_data.get_stock_min(
        symbol=symbols,
        start_date=date_compact,
        end_date=date_compact,
        fields=["symbol", "date", "datetime", "close", "amount"],
        frequency="1m",
    )
    if minute_raw is None or minute_raw.empty:
        raise ValueError(f"{date_compact} 当日分钟线数据为空")

    daily = daily_raw.rename(columns={"symbol": "ts_code", "date": "trade_date"})[
        ["trade_date", "ts_code", "close", "limit_up", "amount"]
    ].copy()
    daily["trade_date"] = pd.to_datetime(daily["trade_date"].astype(str), format="%Y%m%d").dt.strftime("%Y-%m-%d")

    minute = minute_raw.rename(columns={"symbol": "ts_code", "date": "trade_date"})[
        ["trade_date", "ts_code", "datetime", "close", "amount"]
    ].copy()
    minute["trade_date"] = pd.to_datetime(minute["trade_date"].astype(str), format="%Y%m%d").dt.strftime("%Y-%m-%d")

    return daily, minute




def calculate_factor(daily: Any, minute: Any, update_time: str | None = None) -> pd.DataFrame:
    daily_df, minute_df = validate_input(daily, minute)
    update_time = update_time or datetime.now().isoformat(timespec="seconds")

    # Step 1: 涨停板股票池
    pool_mask = [
        _is_limit_up(c, lu) for c, lu in zip(daily_df["close"], daily_df["limit_up"])
    ]
    pool = daily_df[pool_mask].copy()
    if pool.empty:
        raise ValueError("当日无涨停股票，无法计算炸板回封因子")

    # Step 2 & 3: 逐只识别炸板回封并计算分量
    minute_grouped = minute_df.groupby("ts_code", sort=False)
    records: list[dict] = []
    for _, row in pool.iterrows():
        ts_code = row["ts_code"]
        if ts_code not in minute_grouped.groups:
            continue
        bars = minute_grouped.get_group(ts_code)
        closes = bars["close"].tolist()
        amounts = bars["amount"].tolist()
        ret = _detect_break_recovery(closes, amounts, float(row["limit_up"]), float(row["amount"]))
        if ret is None:
            continue
        amt_ratio, _break_bars = ret

        # 契约越界防护：factor_value 必须 ∈ (0, 1]，对超过 1 的情况进行裁剪并记录日志
        if amt_ratio > 1.0:
            logging.warning(
                f"[{row['trade_date']}] {ts_code} 的 amt_ratio={amt_ratio:.4f} > 1.0，"
                f"可能是集合竞价/口径差异导致分钟额之和 > 日额，已裁剪为 1.0"
            )
            amt_ratio = 1.0

        records.append({
            "trade_date": row["trade_date"],
            "ts_code": ts_code,
            "factor_value": amt_ratio,         # A0501: 直接用 amt_ratio
        })

    if not records:
        raise ValueError("当日无炸板回封股票，因子表为空")

    factor = pd.DataFrame.from_records(records)

    # 横截面排名 / 分位 / 信号 / 置信度（与 A00 口径一致）
    factor["rank"] = factor.groupby("trade_date")["factor_value"].rank(ascending=False, method="min").astype(int)

    # 修正 score 计算：使范围真正为 [0, 100]
    def calc_score(group):
        n = len(group)
        if n == 1:
            return pd.Series([100.0], index=group.index)
        # (rank - 1) / (n - 1) * 100，使最小值为 0，最大值为 100
        ranks = group.rank(pct=False, ascending=False)
        return ((ranks - 1) / (n - 1) * 100).round(2)

    factor["score"] = factor.groupby("trade_date")["factor_value"].transform(calc_score)

    # 薄市信号退化防护：样本数 < MIN_SAMPLE_SIZE 时，使用固定阈值 70
    def calc_signal(group):
        n = len(group)
        if n < MIN_SAMPLE_SIZE:
            logging.warning(f"样本数 {n} < {MIN_SAMPLE_SIZE}，使用固定阈值 70 生成 buy 信号")
            return group >= 70
        else:
            return group >= group.quantile(0.7)

    factor["signal"] = factor.groupby("trade_date")["score"].transform(calc_signal)
    factor["signal"] = factor["signal"].map({True: "buy", False: "hold"})
    factor["confidence"] = (factor["score"] / 100).round(4)
    factor["asset_type"] = "stock"
    factor["factor_id"] = FACTOR_ID
    factor["factor_name"] = FACTOR_NAME
    factor["data_version"] = "real-v1"
    factor["update_time"] = update_time

    columns = [
        "trade_date",
        "asset_type",
        "ts_code",
        "factor_id",
        "factor_name",
        "factor_value",
        "score",
        "rank",
        "signal",
        "confidence",
        "data_version",
        "update_time",
    ]
    return factor[columns].sort_values(["trade_date", "rank"]).reset_index(drop=True)


if __name__ == "__main__":
    target_date = os.getenv("PANDA_DATA_TRADE_DATE", "2026-05-28")
    daily_df, minute_df = load_limit_up_break_data(target_date)
    result = calculate_factor(daily_df, minute_df, update_time=datetime.now().isoformat(timespec="seconds"))
    print(result.to_string(index=False))
