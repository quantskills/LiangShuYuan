"""
首板低开低吸因子（A2）计算脚本

信号逻辑：
  T 日：首板（close ≈ limit_up，近 20 交易日无涨停），非 ST，非停牌，非新股
  T+1 日：开盘低开 3%-4%（相对前收盘），以开盘价买入
  T+2 日：开盘价卖出

输出：标准 Parquet 文件，字段符合项目 Alpha 结果规范
"""

import argparse
import os
from datetime import datetime

import numpy as np
import pandas as pd
import panda_data

# 从环境变量获取认证信息
username = os.environ.get("PANDA_DATA_USERNAME")
password = os.environ.get("PANDA_DATA_PASSWORD")
if not username or not password:
    raise ValueError("请设置环境变量 PANDA_DATA_USERNAME 和 PANDA_DATA_PASSWORD")
panda_data.init_token(username=username, password=password)

FACTOR_ID = "A2"
FACTOR_NAME = "首板低开低吸"
ASSET_TYPE = "stock"

# 低开幅度区间
LOW_OPEN_MIN = -0.04  # -4%
LOW_OPEN_MAX = -0.03  # -3%

# 首板窗口：过去 N 个交易日内无涨停
FIRST_BOARD_WINDOW = 20

OUTPUT_PATH = os.path.join(
    os.path.dirname(__file__),
    "../../alpha-a2-production/database.parquet"
)

def fetch_daily(start_date: str, end_date: str) -> pd.DataFrame:
    """拉取 A 股日线数据（含 T+2 多余的缓冲日期由调用方保证）"""
    df = panda_data.get_stock_daily(
        start_date=start_date,
        end_date=end_date,
        fields=["date", "symbol", "name", "open", "close",
                "pre_close", "limit_up", "trade_status", "volume"]
    )
    df = df.rename(columns={"date": "trade_date", "symbol": "ts_code"})
    df["trade_date"] = df["trade_date"].astype(str)
    return df

def fetch_trade_calendar(start_date: str, end_date: str) -> tuple[dict, dict]:
    """获取交易日历，返回 {trade_date -> next_trade_date, next_next_trade_date}"""
    cal = panda_data.get_trade_cal(
        start_date=start_date,
        end_date=end_date,
        exchange="SH",
        is_trading_day=1
    )
    cal = cal.rename(columns={"nature_date": "trade_date"})
    cal["trade_date"] = cal["trade_date"].astype(str)
    cal = cal.sort_values("trade_date").reset_index(drop=True)

    # 构建 T -> T+1 -> T+2 映射
    dates = cal["trade_date"].tolist()
    date_to_t1 = {}
    date_to_t2 = {}
    for i, d in enumerate(dates):
        if i + 1 < len(dates):
            date_to_t1[d] = dates[i + 1]
        if i + 2 < len(dates):
            date_to_t2[d] = dates[i + 2]
    return date_to_t1, date_to_t2


def is_st(name: str) -> bool:
    if not isinstance(name, str):
        return False
    return "ST" in name.upper()


def filter_kcb_bse(ts_code: str) -> bool:
    """过滤科创板（688）和北交所（8xx/4xx 开头）"""
    code = ts_code.split(".")[0]
    return code.startswith("688") or code.startswith("8") or code.startswith("4")


def get_first_board_signals(start_date: str, end_date: str) -> tuple[pd.DataFrame, pd.DataFrame, dict, dict]:
    """
    获取首板信号基础数据，供回测和验证复用。

    返回：
        - signals: 首板信号 DataFrame（trade_date, ts_code, date_t1, date_t2）
        - daily_indexed: 日线数据索引 DataFrame（trade_date, ts_code 为索引）
        - date_to_t1: T -> T+1 映射
        - date_to_t2: T -> T+2 映射
    """
    # 扩展日期范围
    start_dt = pd.Timestamp(start_date)
    fetch_start = (start_dt - pd.Timedelta(days=40)).strftime("%Y%m%d")
    fetch_end_dt = pd.Timestamp(end_date) + pd.Timedelta(days=5)
    fetch_end = fetch_end_dt.strftime("%Y%m%d")

    df = fetch_daily(fetch_start, fetch_end)
    date_to_t1, date_to_t2 = fetch_trade_calendar(fetch_start, fetch_end)

    # 基础过滤
    df = df[~df["name"].apply(is_st)].copy()
    df = df[~df["ts_code"].apply(filter_kcb_bse)].copy()
    df = df[df["trade_status"] == 0].copy()
    df = df[df["volume"] > 0].copy()
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)

    # 计算首板标志
    df["is_limit_up"] = np.abs(df["close"] - df["limit_up"]) < 0.01

    def mark_first_board(group: pd.DataFrame) -> pd.Series:
        prior_limit = group["is_limit_up"].shift(1).fillna(False)
        rolling_sum = prior_limit.rolling(window=FIRST_BOARD_WINDOW, min_periods=1).sum()
        first_board = group["is_limit_up"] & (rolling_sum == 0)
        cumcount = np.arange(len(group))
        first_board = first_board & (cumcount >= FIRST_BOARD_WINDOW)
        return first_board

    df["is_first_board"] = df.groupby("ts_code", group_keys=False).apply(mark_first_board)

    # 仅保留信号日范围内的首板股票
    signals = df[
        (df["trade_date"] >= start_date)
        & (df["trade_date"] <= end_date)
        & df["is_first_board"]
    ][["trade_date", "ts_code"]].copy()

    signals["date_t1"] = signals["trade_date"].map(date_to_t1)
    signals["date_t2"] = signals["trade_date"].map(date_to_t2)
    signals = signals.dropna(subset=["date_t1", "date_t2"])

    daily_indexed = df.set_index(["trade_date", "ts_code"])

    return signals, daily_indexed, date_to_t1, date_to_t2


def compute_factor(start_date: str, end_date: str) -> pd.DataFrame:
    """
    计算因子信号，返回标准格式 DataFrame。

    时间线：
      - 信号日 T：股票低开（T-1 日首板涨停）
      - factor_value = T 日低开幅度（T 日开盘后已知）
      - trade_date = T（低开日），与 factor_value 时间对齐

      拉取数据范围：start_date 往前推 40 日（保证首板窗口） ~ end_date 往后推 3 日（保证 T+1 卖出）
      信号日范围：[start_date, end_date]
    """
    start_dt = pd.Timestamp(start_date)
    fetch_start = (start_dt - pd.Timedelta(days=40)).strftime("%Y%m%d")
    fetch_end_dt = pd.Timestamp(end_date) + pd.Timedelta(days=5)
    fetch_end = fetch_end_dt.strftime("%Y%m%d")

    print(f"[INFO] 拉取日线数据：{fetch_start} ~ {fetch_end}")
    df = fetch_daily(fetch_start, fetch_end)

    print(f"[INFO] 拉取交易日历：{fetch_start} ~ {fetch_end}")
    date_to_t1, date_to_t2 = fetch_trade_calendar(fetch_start, fetch_end)

    df = df[~df["name"].apply(is_st)].copy()
    df = df[~df["ts_code"].apply(filter_kcb_bse)].copy()
    df = df[df["trade_status"] == 0].copy()
    df = df[df["volume"] > 0].copy()

    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)

    df["is_limit_up"] = np.abs(df["close"] - df["limit_up"]) < 0.01

    def mark_first_board(group: pd.DataFrame) -> pd.Series:
        prior_limit = group["is_limit_up"].shift(1).fillna(False)
        rolling_sum = prior_limit.rolling(window=FIRST_BOARD_WINDOW, min_periods=1).sum()
        first_board = group["is_limit_up"] & (rolling_sum == 0)
        cumcount = np.arange(len(group))
        first_board = first_board & (cumcount >= FIRST_BOARD_WINDOW)
        return first_board

    df["is_first_board"] = df.groupby("ts_code", group_keys=False).apply(mark_first_board)

    daily_indexed = df.set_index(["trade_date", "ts_code"])

    prev_trade_date_map = {v: k for k, v in date_to_t1.items()}

    def get_prev_trade_date(date_str):
        return prev_trade_date_map.get(date_str, None)

    signal_dates = df[
        (df["trade_date"] >= start_date)
        & (df["trade_date"] <= end_date)
    ][["trade_date", "ts_code"]].copy()

    signal_dates["prev_trade_date"] = signal_dates["trade_date"].apply(get_prev_trade_date)
    signal_dates = signal_dates.dropna(subset=["prev_trade_date"])

    def was_first_board_on_prev_day(row):
        try:
            return bool(daily_indexed.loc[(row["prev_trade_date"], row["ts_code"]), "is_first_board"])
        except KeyError:
            return False

    signal_dates["prev_day_first_board"] = signal_dates.apply(was_first_board_on_prev_day, axis=1)
    signal_dates = signal_dates[signal_dates["prev_day_first_board"]].copy()

    print(f"[INFO] 首板次日候选数量：{len(signal_dates)}")

    def get_price(trade_date, ts_code, field):
        try:
            return daily_indexed.loc[(trade_date, ts_code), field]
        except KeyError:
            return np.nan

    signal_dates["open_t"] = signal_dates.apply(
        lambda r: get_price(r["trade_date"], r["ts_code"], "open"), axis=1
    )
    signal_dates["pre_close_t"] = signal_dates.apply(
        lambda r: get_price(r["trade_date"], r["ts_code"], "pre_close"), axis=1
    )

    signal_dates = signal_dates.dropna(subset=["open_t", "pre_close_t"])

    signal_dates["low_open_ret"] = (
        (signal_dates["open_t"] - signal_dates["pre_close_t"])
        / signal_dates["pre_close_t"]
    )

    valid_range_mask = (signal_dates["low_open_ret"] >= -0.06) & (signal_dates["low_open_ret"] <= -0.01)
    signal_dates = signal_dates[valid_range_mask].copy()

    print(f"[INFO] 低开幅度在 [-6%, -1%] 范围内的候选数量：{len(signal_dates)}")

    buy_mask = (
        (signal_dates["low_open_ret"] >= LOW_OPEN_MIN)
        & (signal_dates["low_open_ret"] <= LOW_OPEN_MAX)
    )
    signal_dates["signal"] = np.where(buy_mask, "buy", "hold")
    signal_dates["factor_value"] = signal_dates["low_open_ret"]

    mid = (LOW_OPEN_MIN + LOW_OPEN_MAX) / 2
    signal_dates["distance_to_mid"] = np.abs(signal_dates["factor_value"] - mid)

    signal_dates["rank"] = signal_dates.groupby("trade_date")["distance_to_mid"].rank(
        method="first", ascending=True
    ).astype(float)

    def rank_to_score(x):
        if len(x) == 1:
            return pd.Series([100.0], index=x.index)
        return (x.rank(method="first", ascending=True) - 1) / (len(x) - 1) * 100

    signal_dates["score"] = signal_dates.groupby("trade_date")["distance_to_mid"].transform(rank_to_score)
    signal_dates["score"] = signal_dates["score"].clip(0, 100)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    version_str = f"v{datetime.now().strftime('%Y%m%d')}"

    result = pd.DataFrame({
        "trade_date": signal_dates["trade_date"].values,
        "as_of_date": signal_dates["trade_date"].values,
        "asset_type": ASSET_TYPE,
        "ts_code": signal_dates["ts_code"].values,
        "factor_id": FACTOR_ID,
        "factor_name": FACTOR_NAME,
        "factor_value": signal_dates["factor_value"].round(6).values,
        "rank": signal_dates["rank"].round(0).values,
        "score": signal_dates["score"].round(2).values,
        "signal": signal_dates["signal"].values,
        "data_version": version_str,
        "update_time": now_str,
    })

    print(f"[INFO] 输出记录数：{len(result)}（buy 信号：{(result['signal']=='buy').sum()}）")
    return result


def data_quality_check(df: pd.DataFrame) -> bool:
    """生产数据质量检查，返回 True 表示通过"""
    passed = True

    # 主键唯一
    dup = df.duplicated(subset=["trade_date", "ts_code", "factor_id"])
    if dup.any():
        print(f"[ERROR] 主键重复：{dup.sum()} 条")
        passed = False

    # 必填字段非空
    required = ["trade_date", "as_of_date", "asset_type", "ts_code", "factor_id",
                "factor_name", "factor_value", "score", "signal",
                "data_version", "update_time"]
    for col in required:
        if df[col].isna().any():
            print(f"[ERROR] 字段 {col} 含空值：{df[col].isna().sum()} 条")
            passed = False

    # score 范围
    if not df["score"].between(0, 100).all():
        print(f"[ERROR] score 超出范围 [0, 100]")
        passed = False

    # rank 非负（仅 buy 信号有值）
    buy_mask = df["signal"] == "buy"
    if buy_mask.any() and df.loc[buy_mask, "rank"].isna().any():
        print(f"[ERROR] buy 信号的 rank 字段含空值：{df.loc[buy_mask, 'rank'].isna().sum()} 条")
        passed = False

    # signal 枚举
    valid_signals = {"buy", "hold"}
    invalid = ~df["signal"].isin(valid_signals)
    if invalid.any():
        print(f"[ERROR] signal 非法值：{df.loc[invalid, 'signal'].unique()}")
        passed = False

    if passed:
        print("[OK] 数据质量检查通过")
    return passed


def main():
    parser = argparse.ArgumentParser(description="首板低开低吸因子计算")
    parser.add_argument("--start_date", default=None,
                        help="开始日期 YYYYMMDD，默认为一年前")
    parser.add_argument("--end_date", default=None,
                        help="结束日期 YYYYMMDD，默认为今日")
    parser.add_argument("--output", default=None,
                        help="输出 Parquet 路径，默认写入生产目录")
    args = parser.parse_args()

    today = datetime.today()
    end_date = args.end_date or today.strftime("%Y%m%d")
    start_date = args.start_date or (today - pd.Timedelta(days=365)).strftime("%Y%m%d")
    output_path = args.output or os.path.normpath(OUTPUT_PATH)

    print(f"[INFO] 计算范围：{start_date} ~ {end_date}")

    result = compute_factor(start_date, end_date)

    if not data_quality_check(result):
        raise RuntimeError("数据质量检查未通过，请检查数据后重试")

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    result.to_parquet(output_path, index=False)
    print(f"[INFO] 结果已写入：{output_path}")

    # 打印信号样例
    buy_signals = result[result["signal"] == "buy"].sort_values(
        ["trade_date", "score"], ascending=[False, False]
    ).head(10)
    if len(buy_signals) > 0:
        print("\n--- 最新 buy 信号样例 ---")
        print(buy_signals[["trade_date", "ts_code", "factor_value", "score"]].to_string(index=False))


if __name__ == "__main__":
    main()
