import argparse

import numpy as np
import pandas as pd
from scipy.stats import spearmanr


TRADING_DAYS = 252


def calc_daily_rank_ic(data, factor_col, ret_col):
    rows = []
    for date, group in data.groupby("date"):
        if len(group) < 5 or group[factor_col].nunique() < 3 or group[ret_col].nunique() < 3:
            continue
        ic, _ = spearmanr(group[factor_col], group[ret_col])
        if np.isfinite(ic):
            rows.append({"date": date, "rank_ic": ic})
    return pd.DataFrame(rows)


def build_quantile_panel(data, factor_col, groups=5):
    frames = []
    for _, group in data.groupby("date"):
        if len(group) < groups:
            continue
        try:
            group = group.copy()
            group["q"] = pd.qcut(group[factor_col], groups, labels=False, duplicates="drop")
            frames.append(group)
        except ValueError:
            continue
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def max_drawdown(equity):
    return (equity / equity.cummax() - 1).min()


def calc_turnover(qdf):
    top_members = {}
    for date, group in qdf.groupby("date"):
        top_members[date] = set(group[group["q"] == group["q"].max()]["underlying"])
    dates = sorted(top_members)
    values = []
    for i in range(1, len(dates)):
        previous = top_members[dates[i - 1]]
        current = top_members[dates[i]]
        if previous:
            values.append(1 - len(previous & current) / len(previous))
    return np.mean(values) if values else np.nan


def run_backtest(panel_file, train_end, horizons):
    df = pd.read_csv(panel_file)
    df["date"] = pd.to_datetime(df["date"].astype(str))
    train_end = pd.to_datetime(train_end)

    print("BACKTEST REPORT")
    print("Rows:", len(df), "Dates:", df["date"].min(), "to", df["date"].max())

    for horizon in horizons:
        ret_col = f"ret_{horizon}d"
        print("\nHorizon", horizon, "D")

        ic_df = calc_daily_rank_ic(df, "factor_value", ret_col)
        ic_mean = ic_df["rank_ic"].mean()
        ic_std = ic_df["rank_ic"].std()
        icir = ic_mean / ic_std if ic_std > 0 else np.nan
        print("Rank IC:", ic_mean)
        print("ICIR:", icir)

        qdf = build_quantile_panel(df, "factor_value")
        if qdf.empty:
            print("Quantile panel is empty.")
            continue

        quantile_ret = qdf.groupby("q")[ret_col].mean()
        print("Quantile return:")
        print(quantile_ret)

        ls_rows = []
        for date, group in qdf.groupby("date"):
            top = group[group["q"] == group["q"].max()][ret_col].mean()
            bottom = group[group["q"] == group["q"].min()][ret_col].mean()
            ls_rows.append({"date": date, "ls": top - bottom})

        ls_df = pd.DataFrame(ls_rows).sort_values("date")
        mean_ret = ls_df["ls"].mean()
        std_ret = ls_df["ls"].std()
        sharpe = np.sqrt(TRADING_DAYS) * mean_ret / std_ret if std_ret > 0 else np.nan
        ls_df["equity"] = (1 + ls_df["ls"]).cumprod()
        print("Long-short mean:", mean_ret)
        print("Long-short annual:", mean_ret * TRADING_DAYS)
        print("Sharpe:", sharpe)
        print("Win rate:", (ls_df["ls"] > 0).mean())
        print("Max drawdown:", max_drawdown(ls_df["equity"]))
        print("Turnover:", calc_turnover(qdf))

        train = df[df["date"] <= train_end]
        test = df[df["date"] > train_end]
        train_ic = calc_daily_rank_ic(train, "factor_value", ret_col)["rank_ic"].mean()
        test_ic = calc_daily_rank_ic(test, "factor_value", ret_col)["rank_ic"].mean()
        print("OOS train IC:", train_ic)
        print("OOS test IC:", test_ic)

    signal_cols = ["date", "underlying", "factor_value", "score", "rank", "signal"]
    print("\nSignal sample:")
    print(df[signal_cols].sort_values(["date", "rank"]).head(10).to_string(index=False))


def parse_args():
    parser = argparse.ArgumentParser(description="Backtest F7 factor.")
    parser.add_argument("--panel-file", default="main_factor_panel.csv")
    parser.add_argument("--train-end", default="2025-02-28")
    parser.add_argument("--horizons", default="1,5,10")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run_backtest(args.panel_file, args.train_end, [int(x) for x in args.horizons.split(",") if x.strip()])
