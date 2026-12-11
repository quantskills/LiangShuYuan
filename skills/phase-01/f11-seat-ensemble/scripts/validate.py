from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd


SCRIPT_DIR = Path(__file__).resolve().parent

from factor import OUTPUT_COLUMNS, calculate_factor, load_position_data, parse_symbols  # noqa: E402


DEFAULT_INPUT = SCRIPT_DIR.parent / "factor_f11_seat_ensemble_20d.parquet"
REQUIRED_COLUMNS = set(OUTPUT_COLUMNS)


def load_factor(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"因子文件不存在: {path}")
    return pd.read_csv(path) if path.suffix.lower() == ".csv" else pd.read_parquet(path)


def validate_schema(factor: pd.DataFrame) -> dict[str, Any]:
    missing = sorted(REQUIRED_COLUMNS - set(factor.columns))
    extra = sorted(set(factor.columns) - REQUIRED_COLUMNS)
    if missing:
        raise ValueError(f"缺少字段: {missing}")
    if factor.empty:
        raise ValueError("因子文件为空")
    for col in ("factor_value", "score", "raw_signal", "signal", "confidence"):
        factor[col] = pd.to_numeric(factor[col], errors="coerce")
    if factor[["date", "symbol", "factor_id", "factor_name", "data_version"]].isna().any().any():
        raise ValueError("关键标识字段存在空值")
    if not factor["signal"].between(-1.0, 1.0).all():
        raise ValueError("signal 超出 [-1, 1]")
    if not factor["confidence"].between(0.0, 1.0).all():
        raise ValueError("confidence 超出 [0, 1]")
    return {"columns": list(factor.columns), "extra_columns": extra}


def validate_time_order(factor: pd.DataFrame) -> dict[str, Any]:
    work = factor.copy()
    work["date"] = pd.to_datetime(work["date"], errors="coerce")
    if work["date"].isna().any():
        raise ValueError("date 存在无法解析的值")
    duplicated = work.duplicated(["date", "symbol", "factor_id"], keep=False)
    if duplicated.any():
        sample = work.loc[duplicated, ["date", "symbol", "factor_id"]].head(5).to_dict(orient="records")
        raise ValueError(f"重复主键: duplicate_count={int(duplicated.sum())}, sample={sample}")
    bad_symbols: list[str] = []
    for symbol, group in work.groupby("symbol", sort=False):
        if not group["date"].is_monotonic_increasing:
            bad_symbols.append(str(symbol))
    if bad_symbols:
        raise ValueError(f"品种内日期未升序: {bad_symbols[:10]}")
    return {
        "start": str(work["date"].min().date()),
        "end": str(work["date"].max().date()),
        "rows": int(len(work)),
        "symbols": int(work["symbol"].nunique()),
    }


def validate_no_future_function(
    factor: pd.DataFrame,
    positions: pd.DataFrame | None,
    window: int,
    sample_dates: int = 5,
    recompute: bool = False,
) -> dict[str, Any]:
    forbidden = sorted(set(factor.columns) & {"forward_return", "ret_1d", "ret_3d", "ret_5d", "ret_10d", "ret_20d"})
    if forbidden:
        raise ValueError(f"因子输出含未来收益字段: {forbidden}")
    if positions is None:
        return {
            "status": "WARN",
            "pit_check_status": "SKIPPED (no position data)",
            "method": "schema/time-order validation only",
            "warning": "未提供可读取的席位持仓数据，无法执行默认 PIT 截断重算",
        }
    work = factor.copy()
    work["date"] = pd.to_datetime(work["date"], errors="coerce")
    dates = sorted(work["date"].dropna().unique())
    selected = dates[-sample_dates:] if len(dates) > sample_dates else dates
    compare_cols = ["date", "symbol", "factor_value", "raw_signal", "signal", "confidence"]
    checked_rows = 0
    for asof in selected:
        truncated_positions = positions[pd.to_datetime(positions["trade_date"]) <= asof].copy()
        recalculated = calculate_factor(truncated_positions, window=window)
        left = work[work["date"].eq(asof)].sort_values(["symbol"]).reset_index(drop=True)
        right = recalculated[pd.to_datetime(recalculated["date"]).eq(asof)].sort_values(["symbol"]).reset_index(drop=True)
        left_cmp = left[compare_cols].copy()
        right_cmp = right[compare_cols].copy()
        left_cmp["date"] = pd.to_datetime(left_cmp["date"]).dt.strftime("%Y-%m-%d")
        right_cmp["date"] = pd.to_datetime(right_cmp["date"]).dt.strftime("%Y-%m-%d")
        for col in ("factor_value", "raw_signal", "signal", "confidence"):
            left_cmp[col] = pd.to_numeric(left_cmp[col], errors="coerce").round(10)
            right_cmp[col] = pd.to_numeric(right_cmp[col], errors="coerce").round(10)
        if not left_cmp.equals(right_cmp):
            raise ValueError(f"截断到 {pd.Timestamp(asof).date()} 后重算结果不一致")
        checked_rows += len(left_cmp)
    return {
        "status": "PASS",
        "pit_check_status": "PASS",
        "checked_dates": len(selected),
        "checked_rows": int(checked_rows),
        "method": "point-in-time truncate-and-recompute by trade_date",
        "mode": "explicit --recompute-no-future" if recompute else "default lightweight PIT",
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="验证 F11 ENS_DYNAMIC_CONC 因子输出")
    parser.add_argument("--input-parquet", default=str(DEFAULT_INPUT))
    parser.add_argument("--input-posi-file", default="")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--start-date", default="2024-06-01")
    parser.add_argument("--end-date", default="2026-06-22")
    parser.add_argument("--window", type=int, default=20)
    parser.add_argument("--sample-dates", type=int, default=5)
    parser.add_argument("--recompute-no-future", action="store_true", help="执行较慢的截断重算无未来函数检查")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    factor = load_factor(Path(args.input_parquet))
    positions = None
    try:
        symbols = parse_symbols(args.symbols)
        positions = load_position_data(args.input_posi_file, symbols, args.start_date, args.end_date)
    except (FileNotFoundError, ValueError) as exc:
        print(f"warning: PIT truncate-recompute skipped: {exc}", file=sys.stderr)
    report = {
        "schema": validate_schema(factor),
        "time_order": validate_time_order(factor),
        "no_future_function": validate_no_future_function(
            factor,
            positions,
            window=args.window,
            sample_dates=args.sample_dates,
            recompute=args.recompute_no_future,
        ),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
