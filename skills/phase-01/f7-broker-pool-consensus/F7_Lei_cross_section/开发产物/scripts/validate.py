import argparse

import numpy as np
import pandas as pd
from scipy.stats import spearmanr


def calc_rank_ic(data, horizon):
    ret_col = f"ret_{horizon}d"
    ics = []
    for _, group in data.groupby("date"):
        if len(group) < 5 or group["factor_value"].nunique() < 3 or group[ret_col].nunique() < 3:
            continue
        ic, _ = spearmanr(group["factor_value"], group[ret_col])
        if np.isfinite(ic):
            ics.append(ic)
    if not ics:
        return {"mean_ic": np.nan, "std_ic": np.nan, "icir": np.nan, "n": 0}
    values = np.array(ics)
    std = values.std()
    return {"mean_ic": values.mean(), "std_ic": std, "icir": values.mean() / std if std > 0 else np.nan, "n": len(values)}


def calc_long_short(data, horizon):
    ret_col = f"ret_{horizon}d"
    values = []
    for _, group in data.groupby("date"):
        if len(group) < 5:
            continue
        try:
            group = group.copy()
            group["q"] = pd.qcut(group["factor_value"], 5, labels=False, duplicates="drop")
            top = group[group["q"] == group["q"].max()][ret_col].mean()
            bottom = group[group["q"] == group["q"].min()][ret_col].mean()
            values.append(top - bottom)
        except ValueError:
            continue
    if not values:
        return {"mean": np.nan, "std": np.nan, "winrate": np.nan}
    values = np.array(values)
    return {"mean": values.mean(), "std": values.std(), "winrate": (values > 0).mean()}


def validate(panel_file, train_end, horizons):
    df = pd.read_csv(panel_file)
    df["date"] = pd.to_datetime(df["date"].astype(str))
    train_end = pd.to_datetime(train_end)

    required = ["date", "underlying", "factor_value"] + [f"ret_{h}d" for h in horizons]
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")

    print("Layer 1: Look-ahead and key checks")
    print("Duplicate keys:", df.duplicated(subset=["date", "underlying", "factor_id"]).sum())
    print("Factor missing:", df["factor_value"].isna().sum())
    for horizon in horizons:
        print(f"factor vs ret_{horizon}d pearson:", df["factor_value"].corr(df[f"ret_{horizon}d"]))

    train = df[df["date"] <= train_end].copy()
    test = df[df["date"] > train_end].copy()
    print("Train rows:", len(train), "Test rows:", len(test))

    print("\nLayer 2: Overfitting check")
    for horizon in horizons:
        train_ic = calc_rank_ic(train, horizon)
        test_ic = calc_rank_ic(test, horizon)
        decay = np.nan
        if np.isfinite(train_ic["mean_ic"]) and abs(train_ic["mean_ic"]) > 0:
            decay = abs(test_ic["mean_ic"]) / abs(train_ic["mean_ic"])
        print(horizon, "D train IC:", train_ic["mean_ic"], "test IC:", test_ic["mean_ic"], "decay:", decay)

    print("\nLayer 3: Out-of-sample long-short check")
    for horizon in horizons:
        train_ls = calc_long_short(train, horizon)
        test_ls = calc_long_short(test, horizon)
        print(horizon, "D train LS:", train_ls, "test LS:", test_ls)

    print("\nQuantile analysis")
    for horizon in horizons:
        ret_col = f"ret_{horizon}d"
        frames = []
        for _, group in df.groupby("date"):
            if len(group) < 5:
                continue
            try:
                group = group.copy()
                group["q"] = pd.qcut(group["factor_value"], 5, labels=False, duplicates="drop")
                frames.append(group)
            except ValueError:
                continue
        if frames:
            qdf = pd.concat(frames)
            print(horizon, "D")
            print(qdf.groupby("q")[ret_col].mean())


def parse_args():
    parser = argparse.ArgumentParser(description="Validate F7 factor.")
    parser.add_argument("--panel-file", default="main_factor_panel.csv")
    parser.add_argument("--train-end", default="2025-02-28")
    parser.add_argument("--horizons", default="1,5,10")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    validate(args.panel_file, args.train_end, [int(x) for x in args.horizons.split(",") if x.strip()])
