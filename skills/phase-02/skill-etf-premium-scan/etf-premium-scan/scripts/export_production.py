from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from scan import ScanConfig, build_scan_result, load_etf_scan_data


def _default_output_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "etf-premium-scan-output"


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 ETF 折溢价扫描生产 parquet")
    parser.add_argument("--date", required=True, help="交易日期，YYYYMMDD 或 YYYY-MM-DD")
    parser.add_argument("--symbol", default=None, help="ETF 代码，多个用英文逗号分隔")
    parser.add_argument("--exchange", default=None, help="交易所，可选")
    parser.add_argument(
        "--output-dir",
        default=None,
        help="生产结果目录；默认写入 ETF/etf-premium-scan-output",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir).resolve() if args.output_dir else _default_output_dir()
    output_dir.mkdir(parents=True, exist_ok=True)
    history_path = output_dir / "etf_premium_scan.parquet"
    premium_history = pd.read_parquet(history_path) if history_path.exists() else None

    symbols = [s.strip() for s in args.symbol.split(",") if s.strip()] if args.symbol else None
    cr, constituents, daily = load_etf_scan_data(args.date, symbols=symbols, exchange=args.exchange)
    scan, detail = build_scan_result(
        cr,
        constituents,
        daily,
        premium_history=premium_history,
        config=ScanConfig(premium_history_source="existing_scan_output.premium_bp"),
    )

    scan.to_parquet(output_dir / "etf_premium_scan.parquet", index=False)
    detail.to_parquet(output_dir / "etf_constituent_risk.parquet", index=False)
    print(f"已写入: {output_dir / 'etf_premium_scan.parquet'}")
    print(f"已写入: {output_dir / 'etf_constituent_risk.parquet'}")


if __name__ == "__main__":
    main()
