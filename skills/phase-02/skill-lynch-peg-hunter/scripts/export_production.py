from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from build import BUILD_ID, BUILD_NAME, run, sample_input


def _default_output_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "lynch-peg-hunter-output"


def _symbols(value: str | None) -> list[str] | None:
    if not value:
        return None
    out = [item.strip() for item in value.split(",") if item.strip()]
    return out or None


def _json_default(value: Any) -> Any:
    if pd.isna(value):
        return None
    return value


def to_build_result_rows(signals: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for _, row in signals.iterrows():
        payload = row.to_dict()
        rows.append({
            "trade_date": row["trade_date"],
            "build_id": BUILD_ID,
            "build_name": BUILD_NAME,
            "target_id": row["symbol"],
            "result_type": "signal",
            "result_value": row["signal"],
            "result_json": json.dumps(payload, ensure_ascii=False, default=_json_default),
            "source_data_date": row.get("source_data_date"),
            "data_version": row["data_version"],
            "update_time": row["update_time"],
        })
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Export lynch-peg-hunter production parquet")
    parser.add_argument("--date", required=True, help="As-of date, YYYYMMDD or YYYY-MM-DD")
    parser.add_argument("--symbol", default=None, help="Stock symbols, comma-separated. Empty means API default universe.")
    parser.add_argument("--market", default="cn", help="A-share market code: cn/a/ashare")
    parser.add_argument("--exchange", default="SH", help="A-share listing exchange used when symbol is empty")
    parser.add_argument("--max-universe", type=int, default=None, help="Limit A-share universe size for live smoke runs")
    parser.add_argument("--sample", action="store_true", help="Use offline sample input instead of PandaAI data")
    parser.add_argument("--output-dir", default=None, help="Production output directory")
    args = parser.parse_args()

    output_dir = Path(args.output_dir).resolve() if args.output_dir else _default_output_dir()
    output_dir.mkdir(parents=True, exist_ok=True)
    if args.sample:
        input_data = sample_input()
        input_data["as_of_date"] = args.date
        result = run(input_data)
    else:
        result = run(
            {
                "load_from_panda": True,
                "symbols": _symbols(args.symbol),
                "market": args.market,
                "exchange": args.exchange,
                "max_universe": args.max_universe,
                "as_of_date": args.date,
            },
            config={
                "load_from_panda": True,
                "market": args.market,
                "exchange": args.exchange,
                "max_universe": args.max_universe,
                "as_of_date": args.date,
            },
        )
    signals = result["signals"]
    build_results = to_build_result_rows(signals)

    signals_path = output_dir / "lynch_peg_signals.parquet"
    build_results_path = output_dir / "lynch_peg_build_results.parquet"
    signals.to_parquet(signals_path, index=False)
    build_results.to_parquet(build_results_path, index=False)
    print(f"已写入: {signals_path}")
    print(f"已写入: {build_results_path}")


if __name__ == "__main__":
    main()
