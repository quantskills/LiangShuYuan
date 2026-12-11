from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd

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


def _symbols_arg(symbol: str | None) -> list[str] | None:
    if not symbol:
        return None
    return [s.strip() for s in symbol.split(",") if s.strip()]


def _sample_frame(df: pd.DataFrame) -> dict[str, Any]:
    return {
        "rows": int(len(df)),
        "columns": [str(c) for c in df.columns],
        "sample": df.head(3).astype(object).where(pd.notna(df), None).to_dict(orient="records"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="探测 ETF 申赎/成分券/日线接口字段")
    parser.add_argument("--date", required=True, help="交易日期，YYYYMMDD 或 YYYY-MM-DD")
    parser.add_argument("--symbol", default=None, help="ETF 代码，多个用英文逗号分隔")
    parser.add_argument("--exchange", default=None, help="交易所，可选")
    parser.add_argument("--output-json", default=None, help="可选，保存 schema 探测结果")
    args = parser.parse_args()

    _load_env_from_parents()
    import panda_data

    panda_data.init_token(username=_get_env("PANDA_DATA_USERNAME"), password=_get_env("PANDA_DATA_PASSWORD"))
    date_compact = args.date.replace("-", "")
    symbols = _symbols_arg(args.symbol)

    frames = {
        "get_fund_etf_cr": panda_data.get_fund_etf_cr(
            start_date=date_compact,
            end_date=date_compact,
            symbol=symbols,
            exchange=args.exchange,
        ),
        "get_fund_etf_constituents": panda_data.get_fund_etf_constituents(
            start_date=date_compact,
            end_date=date_compact,
            symbol=symbols,
            exchange=args.exchange,
        ),
        "get_fund_daily": panda_data.get_fund_daily(
            start_date=date_compact,
            end_date=date_compact,
            symbol=symbols,
            exchange=args.exchange,
        ),
    }
    report = {name: _sample_frame(df) for name, df in frames.items()}
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)

    if args.output_json:
        Path(args.output_json).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
