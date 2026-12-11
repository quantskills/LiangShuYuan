from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd


SCRIPT_DIR = Path(__file__).resolve().parent
ALPHA_DIR = SCRIPT_DIR.parent
DEFAULT_INPUT = ALPHA_DIR / "factor_f11_seat_ensemble_20d.parquet"
DEFAULT_OUTPUT = ALPHA_DIR / "数据库.parquet"
PRODUCTION_COLUMNS = [
    "trade_date",
    "asset_type",
    "symbol",
    "factor_id",
    "factor_name",
    "factor_value",
    "score",
    "rank",
    "signal",
    "confidence",
    "data_version",
    "signal_oi_accel",
    "signal_vol_gated",
    "signal_cs",
    "update_time",
]
REQUIRED_FACTOR_COLUMNS = {
    "date",
    "symbol",
    "factor_id",
    "factor_name",
    "factor_value",
    "score",
    "signal",
    "confidence",
    "data_version",
}
OPTIONAL_SIGNAL_COLUMNS = ("signal_oi_accel", "signal_vol_gated", "signal_cs")


def load_factor(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"因子文件不存在: {path}")
    frame = pd.read_csv(path) if path.suffix.lower() == ".csv" else pd.read_parquet(path)
    missing = REQUIRED_FACTOR_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"开发因子缺少字段: {sorted(missing)}")
    if frame.empty:
        raise ValueError("开发因子为空")
    return frame


def to_production_schema(factor: pd.DataFrame, update_time: str | None = None) -> pd.DataFrame:
    out = factor.copy()
    timestamp = update_time or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    out["trade_date"] = pd.to_datetime(out["date"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
    out["asset_type"] = "future"
    out["symbol"] = out["symbol"].astype(str).str.upper()
    out["factor_id"] = out["factor_id"].astype(str)
    out["factor_name"] = out["factor_name"].astype(str)
    for col in ("factor_value", "score", "signal", "confidence"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    if "rank" in out.columns:
        out["rank"] = pd.to_numeric(out["rank"], errors="coerce").astype("Int64")
    else:
        out["rank"] = pd.Series(pd.NA, index=out.index, dtype="Int64")
    out["data_version"] = out["data_version"].astype(str)
    for col in OPTIONAL_SIGNAL_COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="coerce") if col in out.columns else float("nan")
    out["update_time"] = timestamp

    production = out[PRODUCTION_COLUMNS].dropna(
        subset=["trade_date", "symbol", "factor_id", "factor_value", "score", "signal", "confidence"]
    )
    if production.empty:
        raise ValueError("生产结果为空")
    duplicated = production.duplicated(["trade_date", "factor_id", "symbol"], keep=False)
    if duplicated.any():
        sample = production.loc[duplicated, ["trade_date", "factor_id", "symbol"]].head(5).to_dict(orient="records")
        raise ValueError(f"生产主键重复: duplicate_count={int(duplicated.sum())}, sample={sample}")
    return production.sort_values(["trade_date", "factor_id", "symbol"]).reset_index(drop=True)


def validate_database(path: Path) -> dict[str, Any]:
    df = pd.read_parquet(path)
    if list(df.columns) != PRODUCTION_COLUMNS:
        raise ValueError(f"生产字段必须严格为 15 列: columns={list(df.columns)}")
    return {
        "output": str(path),
        "rows": int(len(df)),
        "columns": list(df.columns),
        "start": str(df["trade_date"].min()),
        "end": str(df["trade_date"].max()),
        "symbols": int(df["symbol"].nunique()),
        "factor_ids": sorted(df["factor_id"].dropna().astype(str).unique().tolist()),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="转换 F11 ENS_DYNAMIC_CONC 到生产 15 列 parquet")
    parser.add_argument("--input-parquet", default=str(DEFAULT_INPUT))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--update-time", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    factor = load_factor(Path(args.input_parquet))
    production = to_production_schema(factor, update_time=args.update_time or None)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    production.to_parquet(output, index=False)
    report = validate_database(output)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
