from __future__ import annotations

import argparse
import os
from datetime import datetime
from pathlib import Path

import pandas as pd

from scan import ScanConfig, build_scan_result, load_etf_scan_data

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    def load_dotenv(*_args, **_kwargs):
        return False


def _load_env_from_parents() -> None:
    here = Path(__file__).resolve()
    for parent in (here.parent, *here.parents):
        env_path = parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
            return


def _get_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"请先设置环境变量 {name}")
    return value


def _today_compact() -> str:
    return datetime.now().strftime("%Y%m%d")


def _default_output_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "etf-premium-scan-output"


def _init_panda_data():
    _load_env_from_parents()
    import panda_data

    panda_data.init_token(username=_get_env("PANDA_DATA_USERNAME"), password=_get_env("PANDA_DATA_PASSWORD"))
    return panda_data


def resolve_recent_dates(
    panda_data,
    start_date: str,
    end_date: str,
    recent: int,
    anchor_symbol: str,
) -> list[str]:
    daily = panda_data.get_fund_daily(
        start_date=start_date,
        end_date=end_date,
        symbol=[anchor_symbol],
    )
    if daily.empty:
        raise ValueError(f"anchor_symbol {anchor_symbol} 在 {start_date}~{end_date} 没有日线数据")
    cr = panda_data.get_fund_etf_cr(
        start_date=start_date,
        end_date=end_date,
        symbol=[anchor_symbol],
    )
    if cr.empty:
        raise ValueError(f"anchor_symbol {anchor_symbol} 在 {start_date}~{end_date} 没有申赎清单数据")
    daily_dates = set(daily["date"].astype(str).unique())
    cr_dates = set(cr["date"].astype(str).unique())
    dates = sorted(daily_dates & cr_dates)
    if len(dates) < recent:
        raise ValueError(f"日线与申赎清单同时可用的交易日只有 {len(dates)} 个，少于 recent={recent}")
    return dates[-recent:]


def build_discount_history(panda_data, start_date: str, end_date: str) -> pd.DataFrame:
    daily = panda_data.get_fund_daily(start_date=start_date, end_date=end_date)
    if daily.empty:
        raise ValueError("get_fund_daily 未返回历史折溢价数据")
    if "discount_rate" not in daily.columns:
        raise ValueError("get_fund_daily 缺少 discount_rate，无法构造历史 z-score")
    hist = daily[["symbol", "date", "discount_rate"]].copy()
    hist = hist.rename(columns={"symbol": "fund_code", "date": "trade_date"})
    hist["premium_bp"] = pd.to_numeric(hist["discount_rate"], errors="coerce") * 10_000
    hist = hist.dropna(subset=["premium_bp"])
    return hist[["trade_date", "fund_code", "premium_bp"]]


def run_recent_scan(
    dates: list[str],
    premium_history: pd.DataFrame,
    output_dir: Path,
    symbol: str | None = None,
    exchange: str | None = None,
    resume: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    symbols = [s.strip() for s in symbol.split(",") if s.strip()] if symbol else None
    output_dir.mkdir(parents=True, exist_ok=True)
    parts_dir = output_dir / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)

    for index, date in enumerate(dates, start=1):
        scan_part = parts_dir / f"scan_{date}.parquet"
        detail_part = parts_dir / f"detail_{date}.parquet"
        if resume and scan_part.exists() and detail_part.exists():
            print(f"[{index}/{len(dates)}] skipping {date}, part files already exist", flush=True)
            continue

        print(f"[{index}/{len(dates)}] scanning {date} ...", flush=True)
        cr, constituents, daily = load_etf_scan_data(date, symbols=symbols, exchange=exchange)
        scan, detail = build_scan_result(
            cr,
            constituents,
            daily,
            premium_history=premium_history,
            config=ScanConfig(premium_history_source="panda_data.get_fund_daily.discount_rate"),
            update_time=f"{date[:4]}-{date[4:6]}-{date[6:]}T15:30:00",
        )
        scan.to_parquet(scan_part, index=False)
        detail.to_parquet(detail_part, index=False)
        print(f"  rows: scan={len(scan)}, detail={len(detail)}", flush=True)

    scan_parts = [parts_dir / f"scan_{date}.parquet" for date in dates]
    detail_parts = [parts_dir / f"detail_{date}.parquet" for date in dates]
    missing = [str(p) for p in (*scan_parts, *detail_parts) if not p.exists()]
    if missing:
        raise FileNotFoundError(f"部分日期未完成，缺少文件: {missing[:5]}")

    scan_all = pd.concat([pd.read_parquet(p) for p in scan_parts], ignore_index=True)
    detail_all = pd.concat([pd.read_parquet(p) for p in detail_parts], ignore_index=True)
    scan_all.to_parquet(output_dir / "etf_premium_scan.parquet", index=False)
    detail_all.to_parquet(output_dir / "etf_constituent_risk.parquet", index=False)
    return scan_all, detail_all


def main() -> None:
    parser = argparse.ArgumentParser(description="跑最近 N 个交易日的 ETF 真实折溢价扫描")
    parser.add_argument("--recent", type=int, default=20, help="最近交易日数量")
    parser.add_argument("--start-date", default="20260101", help="用于历史 z-score 的起始日期")
    parser.add_argument("--end-date", default=_today_compact(), help="查询截止日期")
    parser.add_argument("--anchor-symbol", default="510300.SH", help="用于解析可用交易日的 ETF")
    parser.add_argument("--dates", default=None, help="指定交易日列表，逗号分隔；传入后不自动解析 recent")
    parser.add_argument("--symbol", default=None, help="可选，限制 ETF 代码，多个逗号分隔")
    parser.add_argument("--exchange", default=None, help="可选，限制交易所")
    parser.add_argument("--output-dir", default=None, help="输出目录；默认写入 ETF/etf-premium-scan-output")
    parser.add_argument("--no-resume", action="store_true", help="忽略已有 parts，强制重跑")
    args = parser.parse_args()

    panda_data = _init_panda_data()
    if args.dates:
        dates = [d.strip().replace("-", "") for d in args.dates.split(",") if d.strip()]
    else:
        dates = resolve_recent_dates(panda_data, args.start_date, args.end_date, args.recent, args.anchor_symbol)
    print(f"resolved dates: {dates[0]} ~ {dates[-1]} ({len(dates)} trading days)")
    premium_history = build_discount_history(panda_data, args.start_date, dates[-1])
    print(f"premium history rows: {len(premium_history)}")

    scan, detail = run_recent_scan(
        dates,
        premium_history,
        Path(args.output_dir).resolve() if args.output_dir else _default_output_dir(),
        symbol=args.symbol,
        exchange=args.exchange,
        resume=not args.no_resume,
    )
    print(f"wrote scan rows: {len(scan)}")
    print(f"wrote detail rows: {len(detail)}")
    print(f"arbitrage signals: {int((scan['signal'] == 'arbitrage').sum())}")
    print(f"blocked rows: {int((scan['signal'] == 'blocked').sum())}")


if __name__ == "__main__":
    main()
