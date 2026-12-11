from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


from factor import DATA_VERSION, calculate_factor, load_bars_from_source, parse_windows


FORWARD_RULES = {
    "4h": "close -> next_open",
    "daily": "close -> next_close",
}


def prepare_panel(bars: pd.DataFrame, factor: pd.DataFrame, freq: str) -> pd.DataFrame:
    prices = bars.sort_values(["symbol", "date"]).copy()
    grouped = prices.groupby("symbol", sort=False)
    if freq == "4h":
        prices["forward_price"] = grouped["open"].shift(-1)
    elif freq == "daily":
        prices["forward_price"] = grouped["close"].shift(-1)
    else:
        raise ValueError("--freq 仅支持 4h 或 daily")
    prices["forward_return"] = prices["forward_price"] / prices["close"] - 1.0

    forward = prices[["date", "symbol", "close", "forward_price", "forward_return"]]
    panel = factor.merge(forward, on=["date", "symbol"], how="inner")
    panel = panel.dropna(subset=["factor_value", "forward_return"])
    return panel.sort_values(["symbol", "date", "window"]).reset_index(drop=True)


def spearman_ic(group: pd.DataFrame) -> float:
    if group["factor_value"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
        return np.nan
    return float(group["factor_value"].rank().corr(group["forward_return"].rank()))


def pearson_ic(group: pd.DataFrame) -> float:
    if group["factor_value"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
        return np.nan
    return float(group["factor_value"].corr(group["forward_return"]))


def symbol_ic(panel: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for (symbol, window), group in panel.groupby(["symbol", "window"], sort=True):
        ic = pearson_ic(group)
        rank_ic = spearman_ic(group)
        if np.isnan(ic) and np.isnan(rank_ic):
            continue
        rows.append(
            {
                "symbol": symbol,
                "window": int(window),
                "ic": ic,
                "rank_ic": rank_ic,
                "observations": int(len(group)),
                "start": str(pd.to_datetime(group["date"]).min()),
                "end": str(pd.to_datetime(group["date"]).max()),
            }
        )
    return pd.DataFrame(rows)


def yearly_ic(panel: pd.DataFrame, min_obs: int = 20) -> dict[str, float]:
    work = panel.copy()
    work["year"] = pd.to_datetime(work["date"]).dt.year
    out: dict[str, float] = {}
    for year, year_panel in work.groupby("year", sort=True):
        values = []
        for _, group in year_panel.groupby(["symbol", "window"], sort=True):
            if len(group) < min_obs:
                continue
            ic = spearman_ic(group)
            if not np.isnan(ic):
                values.append(ic)
        if values:
            out[str(int(year))] = float(np.mean(values))
    return out


def ic_summary(symbol_table: pd.DataFrame) -> dict[str, Any]:
    if symbol_table.empty:
        return {
            "IC": 0.0,
            "RankIC": 0.0,
            "IC_cross_symbol_ratio": 0.0,
            "cross_symbol_ic_std": 0.0,
            "RankIC_cross_symbol_ratio": 0.0,
            "cross_symbol_rank_ic_std": 0.0,
            "note": "IC_cross_symbol_ratio = mean(IC) / std(IC) 衡量品种间IC一致性，非标准时序ICIR",
            "positive_symbols": 0,
            "total_symbols": 0,
            "positive_ratio": 0.0,
            "ic_by_symbol": [],
        }
    values = symbol_table["ic"].dropna()
    rank_values = symbol_table["rank_ic"].dropna()
    positive = int(rank_values.gt(0).sum())
    ic_mean = float(values.mean()) if len(values) else 0.0
    ic_std = float(values.std(ddof=1)) if len(values) > 1 else 0.0
    rank_ic_mean = float(rank_values.mean()) if len(rank_values) else 0.0
    rank_ic_std = float(rank_values.std(ddof=1)) if len(rank_values) > 1 else 0.0
    # IC 跨品种稳定性比率（非标准时序 ICIR）。
    # 每个品种有一条时序 IC，这里的 mean/std 描述品种间 IC 的一致性。
    # 标准时序 ICIR 需每品种内 rolling IC 窗口计算 mean/std 后再平均。
    ic_cross_symbol_ratio = float(ic_mean / ic_std) if ic_std != 0 else 0.0
    rank_ic_cross_symbol_ratio = float(rank_ic_mean / rank_ic_std) if rank_ic_std != 0 else 0.0
    return {
        "IC": ic_mean,
        "IC_cross_symbol_ratio": ic_cross_symbol_ratio,
        "cross_symbol_ic_std": ic_std,
        "RankIC": rank_ic_mean,
        "RankIC_cross_symbol_ratio": rank_ic_cross_symbol_ratio,
        "cross_symbol_rank_ic_std": rank_ic_std,
        "note": "IC_cross_symbol_ratio = mean(IC) / std(IC) 衡量品种间IC一致性，非标准时序ICIR",
        "positive_symbols": positive,
        "total_symbols": int(len(rank_values)),
        "positive_ratio": float(positive / len(rank_values)) if len(rank_values) else 0.0,
        "ic_by_symbol": symbol_table.sort_values("rank_ic", ascending=False).to_dict(orient="records"),
    }


def layered_returns(panel: pd.DataFrame, layers: int = 5) -> dict[str, Any]:
    work = panel.copy()
    work["_layer"] = np.nan
    for _, index in work.groupby(["symbol", "window"], sort=False).groups.items():
        values = work.loc[index, "factor_value"]
        if values.nunique(dropna=True) < 2:
            continue
        ranks = values.rank(method="first", pct=True)
        work.loc[index, "_layer"] = np.ceil(ranks * layers).clip(1, layers)

    layer_table = (
        work.dropna(subset=["_layer"])
        .assign(layer=lambda df: df["_layer"].astype(int))
        .groupby("layer")["forward_return"]
        .agg(["mean", "count"])
        .reset_index()
    )
    by_layer = {
        f"L{int(row['layer'])}": {"mean_return": float(row["mean"]), "count": int(row["count"])}
        for row in layer_table.to_dict(orient="records")
    }
    top = by_layer.get(f"L{layers}", {}).get("mean_return", 0.0)
    bottom = by_layer.get("L1", {}).get("mean_return", 0.0)
    return {"layers": by_layer, "top_minus_bottom": float(top - bottom)}


def max_drawdown(returns: pd.Series) -> float:
    if returns.empty:
        return 0.0
    equity = (1.0 + returns.fillna(0.0)).cumprod()
    drawdown = equity / equity.cummax() - 1.0
    return float(drawdown.min())


def strategy_performance(panel: pd.DataFrame, freq: str) -> dict[str, float]:
    work = panel.sort_values(["symbol", "window", "date"]).copy()
    work["position"] = pd.to_numeric(work["signal"], errors="coerce").fillna(0.0).clip(-1.0, 1.0)
    work["strategy_return"] = work["position"] * work["forward_return"]
    # ⚠️ 每个时点所有品种等权平均 → 诊断指标，非可交易组合。
    # 未扣除手续费/滑点/换月跳价/合约乘数/容量约束，不能直接当策略 Sharpe/ARR/MDD。
    portfolio = work.groupby(["date", "window"], sort=True)["strategy_return"].mean()
    periods = 252 * 3 if freq == "4h" else 252
    mean_ret = portfolio.mean() if len(portfolio) else 0.0
    std_ret = portfolio.std(ddof=1) if len(portfolio) > 1 else 0.0
    sharpe = float(mean_ret / std_ret * np.sqrt(periods)) if std_ret != 0 else 0.0
    cumulative = float((1.0 + portfolio.fillna(0.0)).prod() - 1.0) if len(portfolio) else 0.0
    arr = float((1.0 + cumulative) ** (periods / len(portfolio)) - 1.0) if len(portfolio) and cumulative > -1 else 0.0
    mdd = max_drawdown(portfolio)
    turnover = work.groupby(["symbol", "window"], sort=False)["position"].diff().abs().mean()
    return {
        "IR(SHR*)": sharpe,
        "CR": float(cumulative / abs(mdd)) if mdd < 0 else 0.0,
        "ARR(%)": arr * 100.0,
        "MDD(%)": mdd * 100.0,
        "cumulative_return": cumulative,
        "turnover": float(turnover) if pd.notna(turnover) else 0.0,
    }


def signal_coverage(panel: pd.DataFrame) -> dict[str, Any]:
    signal = panel["signal"].dropna()
    return {
        "rows": int(len(panel)),
        "symbols": int(panel["symbol"].nunique()),
        "non_null_factor_ratio": float(panel["factor_value"].notna().mean()) if len(panel) else 0.0,
        "non_zero_signal_ratio": float(signal.ne(0).mean()) if len(signal) else 0.0,
        "positive_signal_ratio": float(signal.gt(0).mean()) if len(signal) else 0.0,
        "negative_signal_ratio": float(signal.lt(0).mean()) if len(signal) else 0.0,
    }


def run_backtest(bars: pd.DataFrame, freq: str, windows: list[int]) -> dict[str, Any]:
    factor = calculate_factor(bars, freq=freq, windows=windows)
    panel = prepare_panel(bars, factor, freq)
    if panel.empty:
        raise ValueError("回测样本为空")

    symbol_table = symbol_ic(panel)
    if symbol_table.empty:
        raise ValueError("品种内时序 IC 样本为空")

    return {
        "factor_id": "OIPD",
        "factor_name": "OI背离V4.6",
        "data_version": DATA_VERSION,
        "freq": freq,
        "windows": windows,
        "forward_return": FORWARD_RULES[freq],
        "ic_type": "per-symbol time-series IC (Pearson) / RankIC (Spearman)",
        "data_note": (
            "4h price bars use intraday OHLCV, but open_interest is daily OI merged by trade date; "
            "4h OI changes are date-level OI changes, not intraday OI ticks."
            if freq == "4h"
            else "daily price and open_interest use the same daily frequency."
        ),
        "performance_scope": "equal-weight diagnostic portfolio across symbols/windows; not a directly tradable strategy",
        "sample": {
            "start": str(pd.to_datetime(panel["date"]).min()),
            "end": str(pd.to_datetime(panel["date"]).max()),
            "rows": int(len(panel)),
            "symbols": int(panel["symbol"].nunique()),
        },
        "time_series_ic": ic_summary(symbol_table),
        "yearly_time_series_ic": yearly_ic(panel),
        "layered_returns": layered_returns(panel),
        "strategy_performance": strategy_performance(panel, freq),
        "signal_coverage": signal_coverage(panel),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="回测 OI背离 V4.6：品种内时序 IC + 截面增强诊断")
    parser.add_argument("--freq", choices=["4h", "daily"], default="daily")
    parser.add_argument("--start-date", default="2020-02-01")
    parser.add_argument("--end-date", default="2026-06-30")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--windows", default="", help="逗号分隔窗口；4h 默认 2，daily 默认 5")
    parser.add_argument("--input-parquet", default="")
    parser.add_argument("--input-csv", default="")
    parser.add_argument("--output-json", default="", help="回测报告 JSON 输出路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    windows = parse_windows(args.windows, args.freq)
    bars = load_bars_from_source(args)
    report = run_backtest(bars, args.freq, windows)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output_json:
        output = Path(args.output_json)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
