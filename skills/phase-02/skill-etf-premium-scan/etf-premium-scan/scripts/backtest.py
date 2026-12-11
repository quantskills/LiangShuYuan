from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


def run_backtest(scan_panel: pd.DataFrame) -> dict:
    required = {"trade_date", "fund_code", "premium_bp", "net_edge_bp", "signal"}
    missing = required - set(scan_panel.columns)
    if missing:
        raise ValueError(f"扫描结果缺少字段: {sorted(missing)}")

    df = scan_panel.copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values(["fund_code", "trade_date"])
    df["next_premium_bp"] = df.groupby("fund_code")["premium_bp"].shift(-1)
    df["convergence_bp"] = df["premium_bp"].abs() - df["next_premium_bp"].abs()
    signals = df[df["signal"] == "arbitrage"].dropna(subset=["convergence_bp"])

    if signals.empty:
        return {
            "样本数": 0,
            "套利信号数": 0,
            "平均收敛bp": 0.0,
            "收敛胜率": 0.0,
            "平均净边际bp": 0.0,
            "说明": "没有可评估的套利信号；可能是历史窗口太短或门槛过严。",
        }

    win_rate = float((signals["convergence_bp"] > 0).mean())
    return {
        "样本数": int(len(df)),
        "套利信号数": int(len(signals)),
        "平均收敛bp": round(float(signals["convergence_bp"].mean()), 6),
        "收敛胜率": round(win_rate, 6),
        "平均净边际bp": round(float(signals["net_edge_bp"].mean()), 6),
        "中位净边际bp": round(float(signals["net_edge_bp"].median()), 6),
        "评估口径": "T 日信号使用 T+1 折溢价绝对值收敛 bp 评估；正式成交表现需接入真实申赎、成交和费用流水。",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="ETF 折溢价扫描历史评估")
    parser.add_argument("--scan-parquet", required=True, help="历史 etf_premium_scan.parquet")
    args = parser.parse_args()

    path = Path(args.scan_parquet)
    if not path.exists():
        raise FileNotFoundError(path)
    metrics = run_backtest(pd.read_parquet(path))
    for key, value in metrics.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
