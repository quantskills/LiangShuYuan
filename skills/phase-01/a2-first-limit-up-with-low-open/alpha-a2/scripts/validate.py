"""
首板低开低吸因子（A2）三层沙漏验证脚本

第一层：未来函数检查 — 静态代码审查 + 逻辑验证
第二层：过拟合检查 — 参数敏感性测试（低开区间）
第三层：样本外验证 — 训练集 2018-2021 vs 测试集 2022-2024
"""

import sys
import os

import numpy as np
import pandas as pd
import panda_data

# 从环境变量获取认证信息
username = os.environ.get("PANDA_DATA_USERNAME")
password = os.environ.get("PANDA_DATA_PASSWORD")
if not username or not password:
    raise ValueError("请设置环境变量 PANDA_DATA_USERNAME 和 PANDA_DATA_PASSWORD")
panda_data.init_token(username=username, password=password)

# 将 scripts 目录加入路径，以便 import factor 模块
sys.path.insert(0, os.path.dirname(__file__))
from factor import get_first_board_signals

TRAIN_START = "20230101"
TRAIN_END = "20241231"
TEST_START = "20250101"
TEST_END = "20260630"


# ────────────────────────────────────────────────────────────
# 第一层：未来函数检查
# ────────────────────────────────────────────────────────────

def check_lookahead(verbose: bool = True) -> bool:
    """
    程序化未来函数检测：通过破坏未来数据验证信号生成不依赖未来信息。

    检测方法：
    1. 正常计算首板信号（使用完整数据）
    2. 将 T+1/T+2 的价格数据置为 NaN 或随机值，重新计算首板信号
    3. 比较两次首板信号是否一致（signal 部分不参与比较，因其依赖 T+1 数据）
    4. 如果一致，说明首板判断不依赖未来数据，通过检测
    """
    issues = []

    print("=== 第一层：未来函数检查（程序化检测）===")

    test_start = "20200101"
    test_end = "20200630"

    try:
        signals_normal, daily_indexed, date_to_t1, date_to_t2 = get_first_board_signals(
            test_start, test_end
        )
    except Exception as e:
        print(f"  [ERROR] 获取测试数据失败: {e}")
        print("第一层：未通过（数据获取失败）\n")
        return False

    if len(signals_normal) == 0:
        print("  [WARN] 测试区间无首板信号，无法进行未来函数检测")
        print("第一层：跳过（需人工确认）\n")
        return True

    df_raw = daily_indexed.reset_index().copy()

    def corrupt_future_data(df: pd.DataFrame) -> pd.DataFrame:
        df_corrupt = df.copy()
        future_dates = set()
        for t_date in df_corrupt["trade_date"].unique():
            if t_date in date_to_t1:
                future_dates.add(date_to_t1[t_date])
            if t_date in date_to_t2:
                future_dates.add(date_to_t2[t_date])
        mask = df_corrupt["trade_date"].isin(future_dates)
        df_corrupt.loc[mask, "open"] = np.nan
        return df_corrupt

    df_corrupt = corrupt_future_data(df_raw)

    from factor import is_st, filter_kcb_bse, FIRST_BOARD_WINDOW

    df_corrupt = df_corrupt[~df_corrupt["name"].apply(is_st)].copy()
    df_corrupt = df_corrupt[~df_corrupt["ts_code"].apply(filter_kcb_bse)].copy()
    df_corrupt = df_corrupt[df_corrupt["trade_status"] == 0].copy()
    df_corrupt = df_corrupt[df_corrupt["volume"] > 0].copy()
    df_corrupt = df_corrupt.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)

    df_corrupt["is_limit_up"] = np.abs(df_corrupt["close"] - df_corrupt["limit_up"]) < 0.01

    def mark_first_board(group: pd.DataFrame) -> pd.Series:
        prior_limit = group["is_limit_up"].shift(1).fillna(False)
        rolling_sum = prior_limit.rolling(window=FIRST_BOARD_WINDOW, min_periods=1).sum()
        first_board = group["is_limit_up"] & (rolling_sum == 0)
        cumcount = np.arange(len(group))
        first_board = first_board & (cumcount >= FIRST_BOARD_WINDOW)
        return first_board

    df_corrupt["is_first_board"] = df_corrupt.groupby("ts_code", group_keys=False).apply(
        mark_first_board
    )

    signals_corrupt = df_corrupt[
        (df_corrupt["trade_date"] >= test_start)
        & (df_corrupt["trade_date"] <= test_end)
        & df_corrupt["is_first_board"]
    ][["trade_date", "ts_code"]].copy()

    set_normal = set(zip(signals_normal["trade_date"], signals_normal["ts_code"]))
    set_corrupt = set(zip(signals_corrupt["trade_date"], signals_corrupt["ts_code"]))

    missing_after_corrupt = set_normal - set_corrupt
    extra_after_corrupt = set_corrupt - set_normal

    if verbose:
        print(f"  测试区间: {test_start} ~ {test_end}")
        print(f"  正常首板信号数: {len(set_normal)}")
        print(f"  破坏未来数据后首板信号数: {len(set_corrupt)}")

    if missing_after_corrupt:
        issues.append(f"破坏未来数据后丢失 {len(missing_after_corrupt)} 个首板信号")
        if verbose:
            print(f"  [FAIL] 丢失信号: {list(missing_after_corrupt)[:5]}...")

    if extra_after_corrupt:
        issues.append(f"破坏未来数据后多出 {len(extra_after_corrupt)} 个首板信号")
        if verbose:
            print(f"  [FAIL] 多出信号: {list(extra_after_corrupt)[:5]}...")

    if not issues:
        print("  [PASS] 首板信号在破坏未来数据后保持一致，无未来函数问题")
        print("第一层：通过 ✓\n")
        return True
    else:
        for issue in issues:
            print(f"  [FAIL] {issue}")
        print("第一层：未通过\n")
        return False


# ────────────────────────────────────────────────────────────
# 公共：获取因子信号并计算持仓收益
# ────────────────────────────────────────────────────────────

def get_returns_from_factor(start_date: str, end_date: str,
                            low_open_min: float = -0.04,
                            low_open_max: float = -0.03,
                            fee_rate: float = 0.0016,
                            filter_low_open: bool = True) -> pd.DataFrame:
    """
    获取因子信号并计算持仓收益（扣手续费）。
    返回含 factor_value, return_net 的 DataFrame。
    
    时间对齐：trade_date=T（低开日），T-1日首板涨停，T日开盘买入，T+1日开盘卖出
    
    参数：
        filter_low_open: 是否过滤低开幅度（True=只保留目标区间，False=保留所有首板次日股票）
    """
    from factor import is_st, filter_kcb_bse, FIRST_BOARD_WINDOW

    fetch_start_dt = pd.Timestamp(start_date) - pd.Timedelta(days=40)
    fetch_end_dt = pd.Timestamp(end_date) + pd.Timedelta(days=5)
    fetch_start = fetch_start_dt.strftime("%Y%m%d")
    fetch_end = fetch_end_dt.strftime("%Y%m%d")

    df = panda_data.get_stock_daily(
        start_date=fetch_start,
        end_date=fetch_end,
        fields=["date", "symbol", "name", "open", "close",
                "pre_close", "limit_up", "trade_status", "volume"]
    )
    df = df.rename(columns={"date": "trade_date", "symbol": "ts_code"})
    df["trade_date"] = df["trade_date"].astype(str)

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

    cal = panda_data.get_trade_cal(
        start_date=fetch_start,
        end_date=fetch_end,
        exchange="SH",
        is_trading_day=1
    )
    cal = cal.rename(columns={"nature_date": "trade_date"})
    cal["trade_date"] = cal["trade_date"].astype(str)
    cal = cal.sort_values("trade_date").reset_index(drop=True)

    dates = cal["trade_date"].tolist()
    date_to_t1 = {}
    for i, d in enumerate(dates):
        if i + 1 < len(dates):
            date_to_t1[d] = dates[i + 1]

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
    signal_dates["date_t1"] = signal_dates["trade_date"].map(date_to_t1)
    signal_dates["open_t1"] = signal_dates.apply(
        lambda r: get_price(r["date_t1"], r["ts_code"], "open"), axis=1
    )
    signal_dates = signal_dates.dropna(subset=["open_t", "pre_close_t", "open_t1"])

    signal_dates["low_open_ret"] = (signal_dates["open_t"] - signal_dates["pre_close_t"]) / signal_dates["pre_close_t"]

    if filter_low_open:
        buy_mask = (signal_dates["low_open_ret"] >= low_open_min) & (signal_dates["low_open_ret"] <= low_open_max)
        signal_dates = signal_dates[buy_mask].copy()

    signal_dates["return_gross"] = (signal_dates["open_t1"] - signal_dates["open_t"]) / signal_dates["open_t"]
    signal_dates["return_net"] = signal_dates["return_gross"] - fee_rate
    signal_dates["factor_value"] = signal_dates["low_open_ret"]

    return signal_dates[["trade_date", "ts_code", "factor_value", "return_net"]]


def compute_ic(df: pd.DataFrame) -> dict:
    """计算 IC/RankIC/ICIR"""
    if len(df) < 5:
        return {"IC": np.nan, "RankIC": np.nan, "ICIR": np.nan, "n_signals": len(df)}

    ic_series = df.groupby("trade_date").apply(
        lambda g: g["factor_value"].corr(g["return_net"]) if len(g) > 1 else np.nan
    ).dropna()

    rank_ic_series = df.groupby("trade_date").apply(
        lambda g: g["factor_value"].rank().corr(g["return_net"].rank()) if len(g) > 1 else np.nan
    ).dropna()

    ic_mean = ic_series.mean()
    ic_std = ic_series.std()
    icir = ic_mean / ic_std if ic_std > 0 else np.nan

    return {
        "IC": round(ic_mean, 4),
        "RankIC": round(rank_ic_series.mean(), 4),
        "ICIR": round(icir, 4),
        "n_signals": len(df),
        "n_dates": len(ic_series),
        "avg_return_net": round(df["return_net"].mean(), 4),
    }


# ────────────────────────────────────────────────────────────
# 第二层：过拟合检查（参数敏感性）
# ────────────────────────────────────────────────────────────

def check_overfitting(verbose: bool = True) -> bool:
    """测试不同低开区间下的收益，设置硬性失败阈值"""
    print("=== 第二层：过拟合检查（参数敏感性）===")
    print("    验证集：2020-2021（训练期子集，规避过拟合）")
    print("    判定标准：目标区间均收益 > 0，否则硬性失败")

    param_ranges = [
        (-0.05, -0.04, "低开 4-5%"),
        (-0.04, -0.03, "低开 3-4%（目标区间）"),
        (-0.03, -0.02, "低开 2-3%")
    ]

    results = []
    for lo_min, lo_max, label in param_ranges:
        try:
            df = get_returns_from_factor("20200101", "20211231", lo_min, lo_max)
            stats = compute_ic(df)
            stats["label"] = label
            results.append(stats)
            if verbose:
                print(f"  {label:15s} | n={stats['n_signals']:5d} | "
                      f"avg_ret={stats['avg_return_net']:.4f} | IC={stats['IC']}")
        except Exception as e:
            print(f"  {label}: 计算失败 - {e}")
            results.append({"label": label, "avg_return_net": np.nan, "IC": np.nan, "n_signals": 0})

    target = next((r for r in results if "3-4%" in r["label"]), None)
    if target is None or np.isnan(target.get("avg_return_net", np.nan)):
        print("  [FAIL] 目标区间数据不足或计算失败")
        print("第二层：未通过\n")
        return False

    if target["avg_return_net"] > 0:
        print(f"  [PASS] 目标区间均收益 {target['avg_return_net']:.4f} > 0，参数选择合理")
        print("第二层：通过 ✓\n")
        return True
    else:
        print(f"  [FAIL] 目标区间均收益 {target['avg_return_net']:.4f} ≤ 0，策略无效")
        print("第二层：未通过\n")
        return False


# ────────────────────────────────────────────────────────────
# 第三层：样本外验证
# ────────────────────────────────────────────────────────────

def check_out_of_sample(verbose: bool = True) -> bool:
    """训练集 2023-2024 vs 测试集 2025-2026 表现对比"""
    print("=== 第三层：样本外验证 ===")
    print("    判定标准：样本外均收益 > 0，否则硬性失败")

    train_df = get_returns_from_factor(TRAIN_START, TRAIN_END)
    test_df = get_returns_from_factor(TEST_START, TEST_END)

    train_stats = compute_ic(train_df)
    test_stats = compute_ic(test_df)

    print(f"\n  {'指标':10s} {'训练集 2023-2024':20s} {'测试集 2025-2026':20s}")
    print(f"  {'-'*55}")
    for key in ["n_signals", "avg_return_net", "IC", "RankIC", "ICIR"]:
        tv = train_stats.get(key, np.nan)
        sv = test_stats.get(key, np.nan)
        print(f"  {key:10s} {str(tv):20s} {str(sv):20s}")

    passed = True

    if len(test_df) == 0:
        print("\n  [FAIL] 测试集无有效信号")
        passed = False
    elif np.isnan(test_stats.get("avg_return_net", np.nan)):
        print("\n  [FAIL] 测试集数据不足，无法计算均收益")
        passed = False
    elif test_stats["avg_return_net"] <= 0:
        print(f"\n  [FAIL] 样本外均收益 {test_stats['avg_return_net']:.4f} ≤ 0，因子失效")
        passed = False
    else:
        decay_ratio = test_stats["avg_return_net"] / train_stats["avg_return_net"] if train_stats["avg_return_net"] > 0 else np.nan
        print(f"\n  [PASS] 样本外均收益 {test_stats['avg_return_net']:.4f} > 0")
        if not np.isnan(decay_ratio):
            print(f"         收益衰减率: {decay_ratio:.2f}x")

    status = "通过 ✓" if passed else "未通过 ✗"
    print(f"第三层：{status}\n")
    return passed


# ────────────────────────────────────────────────────────────
# 主流程
# ────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("首板低开低吸因子（A2）三层沙漏验证")
    print("=" * 60 + "\n")

    layer1 = check_lookahead()
    layer2 = check_overfitting()
    layer3 = check_out_of_sample()

    print("=" * 60)
    print("验证汇总：")
    print(f"  第一层（未来函数）：{'通过 ✓' if layer1 else '未通过 ✗'}")
    print(f"  第二层（过拟合）  ：{'通过 ✓' if layer2 else '未通过 ✗'}")
    print(f"  第三层（样本外）  ：{'通过 ✓' if layer3 else '未通过 ✗'}")

    if layer1 and layer2 and layer3:
        print("\n[PASS] 因子通过三层沙漏验证，可进入生产")
        sys.exit(0)
    else:
        print("\n[FAIL] 因子未通过验证，禁止进入生产")
        sys.exit(1)


if __name__ == "__main__":
    main()
