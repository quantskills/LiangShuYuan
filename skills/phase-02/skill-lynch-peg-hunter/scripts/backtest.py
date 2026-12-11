from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class BacktestConfig:
    start_date: str = "20240101"
    end_date: str = "20260716"
    top_n: int = 20
    price_field: str = "close"
    min_price: float = 0.01
    output_dir: str = "backtest-output"
    data_version: str = "simple-monthly-topn-v1"


def _config_from(config: dict[str, Any] | BacktestConfig | None) -> BacktestConfig:
    if config is None:
        return BacktestConfig()
    if isinstance(config, BacktestConfig):
        return config
    allowed = {field.name for field in fields(BacktestConfig)}
    unknown = sorted(set(config) - allowed)
    if unknown:
        raise ValueError(f"未知回测配置字段: {unknown}")
    return BacktestConfig(**{k: v for k, v in config.items() if k in allowed})


def _compact_date(value: Any) -> str:
    text = str(value).strip().replace("-", "").replace("/", "")[:8]
    parsed = pd.to_datetime(text, format="%Y%m%d", errors="coerce")
    if pd.isna(parsed):
        parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        raise ValueError(f"日期无法解析: {value}")
    return parsed.strftime("%Y%m%d")


def _dash_date(value: Any) -> str:
    return pd.to_datetime(_compact_date(value), format="%Y%m%d").strftime("%Y-%m-%d")


def _read_table(path: str | Path) -> pd.DataFrame:
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(source)
    suffix = source.suffix.lower()
    if suffix == ".parquet":
        return pd.read_parquet(source)
    if suffix == ".csv":
        return pd.read_csv(source)
    if suffix in {".json", ".jsonl"}:
        return pd.read_json(source, lines=suffix == ".jsonl")
    raise ValueError(f"不支持的数据文件格式: {source.suffix}")


def _normalize_scores(scores: pd.DataFrame) -> pd.DataFrame:
    if scores.empty:
        raise ValueError("signals 数据为空")
    out = scores.copy()
    date_col = next((col for col in ["score_date", "trade_date", "date"] if col in out.columns), None)
    if date_col is None:
        raise ValueError("signals 缺少 score_date/trade_date/date 字段")
    required = {"symbol", "lynch_score"}
    missing = required - set(out.columns)
    if missing:
        raise ValueError(f"signals 缺少字段: {sorted(missing)}")
    out["score_date"] = out[date_col].map(_compact_date)
    out["symbol"] = out["symbol"].astype(str).str.strip()
    out["lynch_score"] = pd.to_numeric(out["lynch_score"], errors="coerce")
    if "peg" in out.columns:
        out["peg"] = pd.to_numeric(out["peg"], errors="coerce")
    else:
        out["peg"] = float("nan")
    if "stock_name" not in out.columns:
        if "name" in out.columns:
            out["stock_name"] = out["name"]
        else:
            out["stock_name"] = ""
    if "signal" not in out.columns:
        out["signal"] = "watch"
    out = out[out["symbol"].ne("") & out["lynch_score"].notna()]
    if out.empty:
        raise ValueError("signals 无有效 symbol/lynch_score")
    return out.drop_duplicates(["score_date", "symbol"], keep="last").reset_index(drop=True)


def _normalize_prices(prices: pd.DataFrame, price_field: str) -> pd.DataFrame:
    if prices.empty:
        raise ValueError("prices 数据为空")
    required = {"symbol", "date", price_field}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"prices 缺少字段: {sorted(missing)}")
    out = prices.copy()
    out["symbol"] = out["symbol"].astype(str).str.strip()
    out["date"] = out["date"].map(_compact_date)
    out[price_field] = pd.to_numeric(out[price_field], errors="coerce")
    if "trade_status" in out.columns:
        out["trade_status"] = pd.to_numeric(out["trade_status"], errors="coerce").fillna(0).astype(int)
    else:
        out["trade_status"] = 0
    if "name" not in out.columns:
        out["name"] = ""
    out = out[out["symbol"].ne("") & out[price_field].notna()]
    return out.drop_duplicates(["symbol", "date"], keep="last").reset_index(drop=True)


def make_monthly_schedule(price_dates: list[str], score_dates: list[str], start_date: str, end_date: str) -> pd.DataFrame:
    start = _compact_date(start_date)
    end = _compact_date(end_date)
    trading_days = sorted(day for day in price_dates if start <= day <= end)
    if len(trading_days) < 2:
        raise ValueError("回测区间内价格交易日不足")

    first_by_month: dict[str, str] = {}
    for day in trading_days:
        first_by_month.setdefault(day[:6], day)
    rebalances = list(first_by_month.values())
    available_scores = sorted(set(score_dates))

    rows: list[dict[str, str]] = []
    for idx, rebalance_date in enumerate(rebalances):
        next_rebalance = rebalances[idx + 1] if idx + 1 < len(rebalances) else None
        exit_date = next_rebalance if next_rebalance and next_rebalance <= end else trading_days[-1]
        if rebalance_date >= exit_date:
            continue
        score_candidates = [day for day in available_scores if day < rebalance_date]
        if not score_candidates:
            continue
        rows.append({
            "period": rebalance_date[:6],
            "score_date": score_candidates[-1],
            "rebalance_date": rebalance_date,
            "exit_date": exit_date,
        })
    return pd.DataFrame(rows)


def _attach_returns(selected: pd.DataFrame, prices: pd.DataFrame, rebalance_date: str, exit_date: str, config: BacktestConfig) -> pd.DataFrame:
    entry = prices.loc[prices["date"].eq(rebalance_date), ["symbol", config.price_field, "trade_status", "name"]].rename(
        columns={config.price_field: "entry_price", "trade_status": "entry_trade_status", "name": "entry_name"}
    )
    exit_ = prices.loc[prices["date"].eq(exit_date), ["symbol", config.price_field, "trade_status"]].rename(
        columns={config.price_field: "exit_price", "trade_status": "exit_trade_status"}
    )
    out = selected.merge(entry, on="symbol", how="left").merge(exit_, on="symbol", how="left")
    out["stock_name"] = out.get("stock_name", "").where(out.get("stock_name", "").astype(str).str.len() > 0, out["entry_name"])
    valid = (
        out["entry_price"].notna()
        & out["exit_price"].notna()
        & (out["entry_price"] > config.min_price)
        & (out["exit_price"] > config.min_price)
        & out["entry_trade_status"].eq(0)
        & out["exit_trade_status"].eq(0)
    )
    out["tradable_in_period"] = valid
    out["period_return"] = float("nan")
    out.loc[valid, "period_return"] = out.loc[valid, "exit_price"] / out.loc[valid, "entry_price"] - 1.0
    tradable_count = int(valid.sum())
    out["weight"] = 0.0
    if tradable_count:
        out.loc[valid, "weight"] = 1.0 / tradable_count
    out["weighted_return"] = out["weight"] * out["period_return"].fillna(0.0)
    return out.drop(columns=["entry_name"], errors="ignore")


def _benchmark_return(prices: pd.DataFrame, rebalance_date: str, exit_date: str, config: BacktestConfig) -> tuple[float, int]:
    entry = prices.loc[prices["date"].eq(rebalance_date), ["symbol", config.price_field, "trade_status"]].rename(
        columns={config.price_field: "entry_price", "trade_status": "entry_trade_status"}
    )
    exit_ = prices.loc[prices["date"].eq(exit_date), ["symbol", config.price_field, "trade_status"]].rename(
        columns={config.price_field: "exit_price", "trade_status": "exit_trade_status"}
    )
    panel = entry.merge(exit_, on="symbol", how="inner")
    valid = (
        panel["entry_price"].notna()
        & panel["exit_price"].notna()
        & (panel["entry_price"] > config.min_price)
        & (panel["exit_price"] > config.min_price)
        & panel["entry_trade_status"].eq(0)
        & panel["exit_trade_status"].eq(0)
    )
    returns = panel.loc[valid, "exit_price"] / panel.loc[valid, "entry_price"] - 1.0
    if returns.empty:
        return float("nan"), 0
    return float(returns.mean()), int(len(returns))


def _portfolio_metrics(monthly: pd.DataFrame) -> dict[str, Any]:
    returns = pd.to_numeric(monthly["portfolio_return"], errors="coerce").dropna()
    benchmark = pd.to_numeric(monthly["benchmark_return"], errors="coerce").dropna()
    if returns.empty:
        return {}
    nav = (1.0 + returns).cumprod()
    drawdown = nav / nav.cummax() - 1.0
    months = len(returns)
    total_return = float(nav.iloc[-1] - 1.0)
    annualized = float(nav.iloc[-1] ** (12.0 / months) - 1.0) if months else float("nan")
    vol = float(returns.std(ddof=1) * math.sqrt(12.0)) if months > 1 else float("nan")
    benchmark_total = float((1.0 + benchmark).prod() - 1.0) if not benchmark.empty else float("nan")
    return {
        "period_count": int(months),
        "total_return": total_return,
        "annualized_return": annualized,
        "annualized_volatility": vol,
        "sharpe_rf0": annualized / vol if vol and not pd.isna(vol) else float("nan"),
        "max_drawdown": float(drawdown.min()),
        "win_rate": float((returns > 0).mean()),
        "average_monthly_return": float(returns.mean()),
        "benchmark_total_return": benchmark_total,
        "excess_total_return": total_return - benchmark_total if pd.notna(benchmark_total) else float("nan"),
    }


def run_backtest_from_data(
    signals: pd.DataFrame,
    prices: pd.DataFrame,
    config: dict[str, Any] | BacktestConfig | None = None,
) -> dict[str, Any]:
    cfg = _config_from(config)
    scores = _normalize_scores(signals)
    price_panel = _normalize_prices(prices, cfg.price_field)
    schedule = make_monthly_schedule(
        price_dates=price_panel["date"].drop_duplicates().tolist(),
        score_dates=scores["score_date"].drop_duplicates().tolist(),
        start_date=cfg.start_date,
        end_date=cfg.end_date,
    )
    if schedule.empty:
        raise ValueError("调仓日程为空")

    holdings_parts: list[pd.DataFrame] = []
    monthly_rows: list[dict[str, Any]] = []
    for _, period in schedule.iterrows():
        score_date = str(period["score_date"])
        rebalance_date = str(period["rebalance_date"])
        exit_date = str(period["exit_date"])
        selected = scores[scores["score_date"].eq(score_date)].sort_values(
            ["lynch_score", "peg", "symbol"],
            ascending=[False, True, True],
            na_position="last",
        ).head(cfg.top_n).copy()
        selected["selection_rank"] = range(1, len(selected) + 1)
        selected["period"] = period["period"]
        selected["rebalance_date"] = rebalance_date
        selected["exit_date"] = exit_date
        holdings = _attach_returns(selected, price_panel, rebalance_date, exit_date, cfg)
        holdings_parts.append(holdings)

        valid = holdings[holdings["tradable_in_period"]]
        portfolio_return = float(valid["period_return"].mean()) if not valid.empty else float("nan")
        benchmark_return, benchmark_count = _benchmark_return(price_panel, rebalance_date, exit_date, cfg)
        monthly_rows.append({
            "period": period["period"],
            "score_date": score_date,
            "rebalance_date": rebalance_date,
            "exit_date": exit_date,
            "selected_count": int(len(selected)),
            "tradable_count": int(len(valid)),
            "portfolio_return": portfolio_return,
            "benchmark_return": benchmark_return,
            "benchmark_count": benchmark_count,
            "excess_return": portfolio_return - benchmark_return if pd.notna(portfolio_return) and pd.notna(benchmark_return) else float("nan"),
            "average_score": float(selected["lynch_score"].mean()) if not selected.empty else float("nan"),
        })

    holdings = pd.concat(holdings_parts, ignore_index=True) if holdings_parts else pd.DataFrame()
    monthly = pd.DataFrame(monthly_rows)
    monthly["portfolio_nav"] = (1.0 + monthly["portfolio_return"].fillna(0.0)).cumprod()
    monthly["benchmark_nav"] = (1.0 + monthly["benchmark_return"].fillna(0.0)).cumprod()
    monthly["excess_nav"] = monthly["portfolio_nav"] / monthly["benchmark_nav"].replace(0, float("nan"))
    nav = monthly[["period", "score_date", "rebalance_date", "exit_date", "portfolio_nav", "benchmark_nav", "excess_nav"]].copy()
    summary = {
        "config": asdict(cfg),
        "metrics": _portfolio_metrics(monthly),
        "warnings": ["简版回测只消费已准备好的 signals 和 prices，不负责实时拉数或全市场评分"],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    return {"holdings": holdings, "monthly_returns": monthly, "nav": nav, "summary": summary}


def _json_default(value: Any) -> Any:
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if pd.isna(value):
        return None
    return value


def _pct(value: Any) -> str:
    if value is None or pd.isna(value):
        return "NA"
    return f"{float(value) * 100:.2f}%"


def _write_summary_md(result: dict[str, Any], path: Path) -> None:
    metrics = result["summary"].get("metrics", {})
    monthly = result["monthly_returns"]
    lines = [
        "# lynch-peg-hunter 简版回测摘要",
        "",
        "## 核心指标",
        "",
        f"- 区间数：{metrics.get('period_count', 0)}",
        f"- 组合总收益：{_pct(metrics.get('total_return'))}",
        f"- 年化收益：{_pct(metrics.get('annualized_return'))}",
        f"- 年化波动：{_pct(metrics.get('annualized_volatility'))}",
        f"- 最大回撤：{_pct(metrics.get('max_drawdown'))}",
        f"- 胜率：{_pct(metrics.get('win_rate'))}",
        f"- 等权价格池基准总收益：{_pct(metrics.get('benchmark_total_return'))}",
        f"- 超额总收益：{_pct(metrics.get('excess_total_return'))}",
        "",
        "## 月度收益",
        "",
    ]
    cols = [col for col in ["period", "score_date", "rebalance_date", "exit_date", "portfolio_return", "benchmark_return", "excess_return", "tradable_count"] if col in monthly.columns]
    lines.append(monthly[cols].to_markdown(index=False) if not monthly.empty else "无月度收益。")
    warnings = result["summary"].get("warnings", [])
    if warnings:
        lines.extend(["", "## 口径提示", ""])
        lines.extend([f"- {warning}" for warning in warnings])
    path.write_text("\n".join(lines), encoding="utf-8")


def write_outputs(result: dict[str, Any], output_dir: str | Path) -> None:
    path = Path(output_dir)
    path.mkdir(parents=True, exist_ok=True)
    result["holdings"].to_parquet(path / "holdings.parquet", index=False)
    result["monthly_returns"].to_parquet(path / "monthly_returns.parquet", index=False)
    result["nav"].to_parquet(path / "nav.parquet", index=False)
    with (path / "summary.json").open("w", encoding="utf-8") as f:
        json.dump(result["summary"], f, ensure_ascii=False, indent=2, default=_json_default)
    _write_summary_md(result, path / "summary.md")


def run_backtest(
    signals_path: str | Path,
    prices_path: str | Path,
    config: dict[str, Any] | BacktestConfig | None = None,
) -> dict[str, Any]:
    result = run_backtest_from_data(_read_table(signals_path), _read_table(prices_path), config=config)
    write_outputs(result, _config_from(config).output_dir)
    return result


def run_sample_backtest(output_dir: str | Path = "backtest-output-sample") -> dict[str, Any]:
    dates = pd.bdate_range("2024-01-01", "2024-05-31").strftime("%Y%m%d").tolist()
    scores = pd.DataFrame([
        {"score_date": "20231229", "symbol": "AAA", "stock_name": "样例A", "lynch_score": 90, "peg": 0.6, "signal": "watch"},
        {"score_date": "20231229", "symbol": "BBB", "stock_name": "样例B", "lynch_score": 80, "peg": 0.9, "signal": "watch"},
        {"score_date": "20231229", "symbol": "CCC", "stock_name": "样例C", "lynch_score": 60, "peg": 1.2, "signal": "watch"},
        {"score_date": "20240131", "symbol": "AAA", "stock_name": "样例A", "lynch_score": 85, "peg": 0.7, "signal": "watch"},
        {"score_date": "20240131", "symbol": "BBB", "stock_name": "样例B", "lynch_score": 91, "peg": 0.5, "signal": "watch"},
        {"score_date": "20240131", "symbol": "CCC", "stock_name": "样例C", "lynch_score": 65, "peg": 1.0, "signal": "watch"},
        {"score_date": "20240229", "symbol": "AAA", "stock_name": "样例A", "lynch_score": 70, "peg": 0.8, "signal": "watch"},
        {"score_date": "20240229", "symbol": "BBB", "stock_name": "样例B", "lynch_score": 86, "peg": 0.8, "signal": "watch"},
        {"score_date": "20240229", "symbol": "CCC", "stock_name": "样例C", "lynch_score": 88, "peg": 0.7, "signal": "watch"},
        {"score_date": "20240329", "symbol": "AAA", "stock_name": "样例A", "lynch_score": 92, "peg": 0.5, "signal": "watch"},
        {"score_date": "20240329", "symbol": "BBB", "stock_name": "样例B", "lynch_score": 70, "peg": 1.2, "signal": "watch"},
        {"score_date": "20240329", "symbol": "CCC", "stock_name": "样例C", "lynch_score": 60, "peg": 1.4, "signal": "watch"},
        {"score_date": "20240430", "symbol": "AAA", "stock_name": "样例A", "lynch_score": 80, "peg": 0.9, "signal": "watch"},
        {"score_date": "20240430", "symbol": "BBB", "stock_name": "样例B", "lynch_score": 78, "peg": 0.9, "signal": "watch"},
        {"score_date": "20240430", "symbol": "CCC", "stock_name": "样例C", "lynch_score": 95, "peg": 0.4, "signal": "watch"},
    ])
    price_rows: list[dict[str, Any]] = []
    start_price = {"AAA": 10.0, "BBB": 20.0, "CCC": 15.0}
    drift = {"AAA": 0.0012, "BBB": 0.0004, "CCC": -0.0001}
    names = {"AAA": "样例A", "BBB": "样例B", "CCC": "样例C"}
    for idx, day in enumerate(dates):
        for symbol, base in start_price.items():
            close = base * (1.0 + drift[symbol]) ** idx
            price_rows.append({"date": day, "symbol": symbol, "name": names[symbol], "close": close, "trade_status": 0})
    cfg = BacktestConfig(start_date="20240101", end_date="20240531", top_n=2, output_dir=str(output_dir))
    result = run_backtest_from_data(scores, pd.DataFrame(price_rows), cfg)
    write_outputs(result, output_dir)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Simple monthly top-N equal-weight backtest")
    parser.add_argument("--signals", default=None, help="Signals table: parquet/csv/json/jsonl")
    parser.add_argument("--prices", default=None, help="Prices table: parquet/csv/json/jsonl")
    parser.add_argument("--start-date", default="20240101", help="Backtest start date, YYYYMMDD")
    parser.add_argument("--end-date", default="20260716", help="Backtest end date, YYYYMMDD")
    parser.add_argument("--top-n", type=int, default=20, help="Number of highest-score stocks to hold")
    parser.add_argument("--price-field", default="close", help="Price column name")
    parser.add_argument("--output-dir", default="backtest-output", help="Output directory")
    parser.add_argument("--sample", action="store_true", help="Run tiny offline sample backtest")
    args = parser.parse_args()

    if args.sample:
        result = run_sample_backtest(args.output_dir)
    else:
        if not args.signals or not args.prices:
            raise SystemExit("--signals 和 --prices 必须同时提供；或使用 --sample 运行离线样例")
        cfg = BacktestConfig(
            start_date=args.start_date,
            end_date=args.end_date,
            top_n=args.top_n,
            price_field=args.price_field,
            output_dir=args.output_dir,
        )
        result = run_backtest(args.signals, args.prices, cfg)
    print(json.dumps(result["summary"]["metrics"], ensure_ascii=False, indent=2, default=_json_default))
    print(f"output_dir={Path(args.output_dir).resolve()}")


if __name__ == "__main__":
    main()
