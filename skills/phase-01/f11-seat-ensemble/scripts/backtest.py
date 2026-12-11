from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


SCRIPT_DIR = Path(__file__).resolve().parent
ALPHA_DIR = SCRIPT_DIR.parent
DATA_DIR = ALPHA_DIR / "data"

from factor import DEFAULT_OUTPUT  # noqa: E402


def load_factor(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"因子文件不存在: {path}")
    return pd.read_csv(path) if path.suffix.lower() == ".csv" else pd.read_parquet(path)


def load_daily_prices(symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for symbol in symbols:
        path = DATA_DIR / "pandaai_future_daily" / f"{symbol}_daily.parquet"
        if not path.exists():
            continue
        frame = pd.read_parquet(path)
        date_col = "date" if "date" in frame.columns else "trade_date"
        frame = frame.rename(columns={date_col: "date"}).copy()
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
        frame["symbol"] = symbol
        frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
        frame = frame[frame["date"].between(pd.Timestamp(start_date), pd.Timestamp(end_date))]
        frames.append(frame[["date", "symbol", "close"]])
    if not frames:
        raise FileNotFoundError("未找到 daily 价格数据")
    return pd.concat(frames, ignore_index=True, sort=False).sort_values(["symbol", "date"])


def prepare_panel(factor: pd.DataFrame, horizon: int = 20) -> pd.DataFrame:
    work = factor.copy()
    work["date"] = pd.to_datetime(work["date"], errors="coerce")
    symbols = sorted(work["symbol"].dropna().astype(str).unique())
    prices = load_daily_prices(
        symbols,
        str(work["date"].min().date()),
        str((work["date"].max() + pd.Timedelta(days=horizon * 3)).date()),
    )
    prices["forward_close"] = prices.groupby("symbol", sort=False)["close"].shift(-horizon)
    prices["forward_return"] = prices["forward_close"] / prices["close"] - 1.0
    panel = work.merge(prices[["date", "symbol", "close", "forward_return"]], on=["date", "symbol"], how="inner")
    return panel.dropna(subset=["factor_value", "signal", "forward_return"]).sort_values(["symbol", "date"])


def pearson_ic(group: pd.DataFrame) -> float:
    if group["factor_value"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
        return np.nan
    return float(group["factor_value"].corr(group["forward_return"]))


def spearman_ic(group: pd.DataFrame) -> float:
    if group["factor_value"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
        return np.nan
    return float(group["factor_value"].rank().corr(group["forward_return"].rank()))


def symbol_ic(panel: pd.DataFrame, min_obs: int = 30) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for symbol, group in panel.groupby("symbol", sort=True):
        if len(group) < min_obs:
            continue
        rows.append(
            {
                "symbol": symbol,
                "observations": int(len(group)),
                "ic": pearson_ic(group),
                "rank_ic": spearman_ic(group),
                "start": str(pd.to_datetime(group["date"]).min().date()),
                "end": str(pd.to_datetime(group["date"]).max().date()),
            }
        )
    return pd.DataFrame(rows)


def daily_ic_series(panel: pd.DataFrame) -> pd.Series:
    values: list[float] = []
    for _, group in panel.groupby("date", sort=True):
        if group["factor_value"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
            continue
        values.append(float(group["factor_value"].rank().corr(group["forward_return"].rank())))
    return pd.Series(values, dtype=float)


def layered_returns(panel: pd.DataFrame, layers: int = 5) -> dict[str, Any]:
    work = panel.copy()
    work["_layer"] = np.nan
    for _, idx in work.groupby("symbol", sort=False).groups.items():
        values = work.loc[idx, "factor_value"]
        if values.nunique(dropna=True) < 2:
            continue
        work.loc[idx, "_layer"] = np.ceil(values.rank(method="first", pct=True) * layers).clip(1, layers)
    table = (
        work.dropna(subset=["_layer"])
        .assign(layer=lambda df: df["_layer"].astype(int))
        .groupby("layer")["forward_return"]
        .agg(["mean", "count"])
        .reset_index()
    )
    by_layer = {
        f"L{int(row['layer'])}": {"mean_return": float(row["mean"]), "count": int(row["count"])}
        for row in table.to_dict(orient="records")
    }
    return {
        "layers": by_layer,
        "top_minus_bottom": float(by_layer.get(f"L{layers}", {}).get("mean_return", 0.0) - by_layer.get("L1", {}).get("mean_return", 0.0)),
    }


def max_drawdown(returns: pd.Series) -> float:
    if returns.empty:
        return 0.0
    equity = (1.0 + returns.fillna(0.0)).cumprod()
    drawdown = equity / equity.cummax() - 1.0
    return float(drawdown.min())


def strategy_performance(panel: pd.DataFrame) -> dict[str, float]:
    work = panel.copy()
    work["position"] = pd.to_numeric(work["signal"], errors="coerce").fillna(0.0).clip(-1.0, 1.0)
    work["strategy_return"] = work["position"] * work["forward_return"]
    portfolio = work.groupby("date", sort=True)["strategy_return"].mean()
    mean_ret = portfolio.mean() if len(portfolio) else 0.0
    std_ret = portfolio.std(ddof=1) if len(portfolio) > 1 else 0.0
    sharpe = float(mean_ret / std_ret * np.sqrt(252 / 20)) if std_ret != 0 else 0.0
    cumulative = float((1.0 + portfolio.fillna(0.0)).prod() - 1.0) if len(portfolio) else 0.0
    mdd = max_drawdown(portfolio)
    win_rate = float(work.loc[work["position"].ne(0), "strategy_return"].gt(0).mean()) if work["position"].ne(0).any() else 0.0
    return {
        "Sharpe": sharpe,
        "WinRate": win_rate,
        "cumulative_return": cumulative,
        "MDD": mdd,
        "turnover": float(work.groupby("symbol", sort=False)["position"].diff().abs().mean()),
    }


def run_backtest(factor: pd.DataFrame, horizon: int = 20) -> dict[str, Any]:
    panel = prepare_panel(factor, horizon=horizon)
    if panel.empty:
        raise ValueError("回测样本为空")
    symbol_table = symbol_ic(panel)
    rank_values = symbol_table["rank_ic"].dropna()
    ic_values = symbol_table["ic"].dropna()
    ic_series = daily_ic_series(panel)
    icir = float(ic_series.mean() / ic_series.std(ddof=1)) if len(ic_series) > 1 and ic_series.std(ddof=1) != 0 else 0.0
    return {
        "factor_id": str(factor["factor_id"].iloc[0]),
        "factor_name": str(factor["factor_name"].iloc[0]),
        "forward_return": f"T close -> T+{horizon} close",
        "ic_type": "per-symbol time-series IC; daily ICIR is diagnostic cross-symbol rank IC series",
        "performance_scope": "equal-weight diagnostic portfolio, no fee/slippage/capacity constraints",
        "sample": {
            "start": str(pd.to_datetime(panel["date"]).min().date()),
            "end": str(pd.to_datetime(panel["date"]).max().date()),
            "rows": int(len(panel)),
            "symbols": int(panel["symbol"].nunique()),
        },
        "IC": float(ic_values.mean()) if len(ic_values) else 0.0,
        "RankIC": float(rank_values.mean()) if len(rank_values) else 0.0,
        "ICIR": icir,
        "positive_symbol_ratio": float(rank_values.gt(0).mean()) if len(rank_values) else 0.0,
        "time_series_ic_by_symbol": symbol_table.sort_values("rank_ic", ascending=False).to_dict(orient="records"),
        "layered_returns": layered_returns(panel),
        "strategy_performance": strategy_performance(panel),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="回测 F11 席位动态 ensemble 因子")
    parser.add_argument("--input-parquet", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--horizon", type=int, default=20)
    parser.add_argument("--output-json", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    report = run_backtest(load_factor(Path(args.input_parquet)), horizon=args.horizon)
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
