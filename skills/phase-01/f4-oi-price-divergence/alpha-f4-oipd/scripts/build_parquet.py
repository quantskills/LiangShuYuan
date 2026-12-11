from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd


SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parents[0]
DEFAULT_OUTPUT = SKILL_DIR / "数据库.parquet"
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
OPTIONAL_ENHANCEMENT_COLUMNS = (
    "signal_oi_accel",
    "signal_vol_gated",
    "signal_cs",
)
REQUIRED_FACTOR_COLUMNS = {
    "date",
    "symbol",
    "factor_id",
    "factor_name",
    "factor_value",
    "score",
    "rank",
    "signal",
    "confidence",
    "data_version",
}


def parse_input_paths(value: str) -> list[Path]:
    if value.strip():
        return [Path(item.strip()) for item in value.split(",") if item.strip()]

    candidates = [
        *SKILL_DIR.glob("factor_oipd_v4_6_*.parquet"),
        *SKILL_DIR.glob("factor_oipd_v3_5_*.parquet"),
        *Path.cwd().glob("factor_oipd_v4_6_*.parquet"),
        *Path.cwd().glob("factor_oipd_v3_5_*.parquet"),
    ]
    seen: set[Path] = set()
    paths: list[Path] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            paths.append(path)
    return paths


def load_factor_frames(paths: list[Path]) -> pd.DataFrame:
    if not paths:
        raise FileNotFoundError("未找到开发因子 parquet，请传入 --input-parquet")

    frames: list[pd.DataFrame] = []
    for path in paths:
        if not path.exists():
            raise FileNotFoundError(f"因子文件不存在: {path}")
        frame = pd.read_parquet(path)
        missing = REQUIRED_FACTOR_COLUMNS - set(frame.columns)
        if missing:
            raise ValueError(f"{path} 缺少字段: {sorted(missing)}")
        frames.append(frame)

    out = pd.concat(frames, ignore_index=True, sort=False)
    if out.empty:
        raise ValueError("开发因子 parquet 为空，不能生成生产结果")
    return out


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
    out["rank"] = pd.to_numeric(out["rank"], errors="coerce").astype("Int64")
    out["data_version"] = out["data_version"].astype(str)
    for col in OPTIONAL_ENHANCEMENT_COLUMNS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
        else:
            out[col] = float("nan")
    out["update_time"] = timestamp

    before_drop = len(out)
    production = out[PRODUCTION_COLUMNS].dropna(
        subset=["trade_date", "symbol", "factor_id", "factor_value", "score", "signal", "confidence"]
    )
    dropped_rows = before_drop - len(production)
    production.attrs["input_rows"] = int(before_drop)
    production.attrs["dropped_rows"] = int(dropped_rows)
    if production.empty:
        raise ValueError("生产结果为空，请检查开发因子字段和日期格式")

    production["_abs_factor_value"] = production["factor_value"].abs()
    # If contract-level inputs were collapsed to product symbols upstream,
    # retain the strongest remaining signal for each production key.
    production = (
        production.sort_values(
            ["trade_date", "factor_id", "symbol", "_abs_factor_value"],
            ascending=[True, True, True, False],
        )
        .drop_duplicates(["trade_date", "factor_id", "symbol"], keep="first")
        .drop(columns=["_abs_factor_value"])
        .reset_index(drop=True)
    )
    primary_key = ["trade_date", "factor_id", "symbol"]
    duplicated = production.duplicated(subset=primary_key, keep=False)
    if duplicated.any():
        conflicts = production.loc[duplicated, primary_key].head(5)
        raise ValueError(
            "生产结果存在重复主键: "
            f"duplicate_count={int(duplicated.sum())}, "
            f"first_5_conflicts={conflicts.to_dict(orient='records')}"
        )
    return production


def write_database(production: pd.DataFrame, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    production.to_parquet(output, index=False)


def validate_database(path: Path) -> dict[str, Any]:
    df = pd.read_parquet(path)
    columns = list(df.columns)
    required_columns = [col for col in PRODUCTION_COLUMNS if col not in OPTIONAL_ENHANCEMENT_COLUMNS]
    missing = [col for col in required_columns if col not in columns]
    if missing:
        raise ValueError(f"生产字段缺少必选列: {missing}; columns={columns}")
    return {
        "output": str(path),
        "rows": int(len(df)),
        "columns": columns,
        "start": str(df["trade_date"].min()),
        "end": str(df["trade_date"].max()),
        "symbols": int(df["symbol"].nunique()),
        "factor_ids": sorted(df["factor_id"].dropna().astype(str).unique().tolist()),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="将 OIPD 因子 parquet 转换为生产 数据库.parquet")
    parser.add_argument("--input-parquet", default="", help="逗号分隔的因子 parquet；默认查找 skill 根目录")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="生产 parquet 输出路径")
    parser.add_argument("--update-time", default="", help="可选：覆盖 update_time")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    paths = parse_input_paths(args.input_parquet)
    factor = load_factor_frames(paths)
    production = to_production_schema(factor, update_time=args.update_time or None)
    input_rows = int(production.attrs.get("input_rows", len(factor)))
    dropped_rows = int(production.attrs.get("dropped_rows", 0))
    output = Path(args.output)
    write_database(production, output)
    report = validate_database(output)
    report["input_rows"] = input_rows
    report["dropped_rows"] = dropped_rows
    report["drop_policy"] = "drop rows missing required production fields before duplicate-key validation"
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
