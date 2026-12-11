from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


SKILL_DIR = Path(__file__).resolve().parents[1]
FACTOR_ID_PREFIX = "OIPD"
FACTOR_NAME_PREFIX = "OI背离V4.6"
DATA_VERSION = "4.6"
OUTPUT_COLUMNS = [
    "date",
    "symbol",
    "freq",
    "window",
    "factor_id",
    "factor_name",
    "factor_value",
    "score",
    "rank",
    "raw_signal",
    "signal",
    "confidence",
    "data_version",
    "signal_oi_accel",
    "signal_vol_gated",
    "signal_cs",
]
REQUIRED_BARS = {"date", "symbol", "open", "high", "low", "close", "volume", "open_interest"}
DEFAULT_WINDOWS = {"4h": [2], "daily": [5]}


def parse_symbols(value: str | None) -> list[str] | None:
    if value is None or not value.strip():
        return None
    return [item.strip().upper() for item in value.split(",") if item.strip()]


def parse_windows(value: str | None, freq: str) -> list[int]:
    if not value:
        return list(DEFAULT_WINDOWS[freq])
    windows = [int(item.strip()) for item in value.split(",") if item.strip()]
    if not windows:
        raise ValueError("--windows 不能为空")
    if any(window <= 0 for window in windows):
        raise ValueError("--windows 必须为正整数")
    return windows


def parse_freq_windows(value: str | None = None, freq: str = "4h") -> dict[str, list[int]]:
    if not value:
        return {freq: list(DEFAULT_WINDOWS[freq])}
    if ":" not in value:
        return {freq: parse_windows(value, freq)}

    out: dict[str, list[int]] = {}
    for item in value.split(";"):
        if not item.strip():
            continue
        key, raw_windows = item.split(":", 1)
        key = key.strip()
        if key not in DEFAULT_WINDOWS:
            raise ValueError("--freq-windows 仅支持 4h 或 daily")
        out[key] = parse_windows(raw_windows, key)
    if not out:
        raise ValueError("--freq-windows 不能为空")
    return out


def normalize_signal(value: pd.Series) -> pd.Series:
    return pd.to_numeric(value, errors="coerce").clip(-1.0, 1.0)


def _rolling_zscore(series: pd.Series, lookback: int = 60) -> pd.Series:
    values = pd.to_numeric(series, errors="coerce")
    mean = values.rolling(lookback, min_periods=max(8, lookback // 4)).mean()
    std = values.rolling(lookback, min_periods=max(8, lookback // 4)).std(ddof=0)
    return ((values - mean) / std.replace(0.0, np.nan)).replace([np.inf, -np.inf], np.nan)


def _tanh_clip(series: pd.Series, scale: float = 2.0) -> pd.Series:
    values = pd.to_numeric(series, errors="coerce").fillna(0.0)
    return pd.Series(np.tanh(values / scale), index=series.index).clip(-1.0, 1.0)


def normalize_bars(raw: pd.DataFrame, freq: str) -> pd.DataFrame:
    if raw.empty:
        return pd.DataFrame(columns=[*REQUIRED_BARS, "freq", "roll_flag"])

    rename_map = {
        "trade_date": "date",
        "datetime": "date",
        "time": "date",
        "ts_code": "symbol",
        "code": "symbol",
        "underlying_symbol": "symbol",
        "oi": "open_interest",
        "openinterest": "open_interest",
        "open_int": "open_interest",
        "vol": "volume",
    }
    # Only rename if the target column doesn't already exist (prevents duplicate
    # columns when e.g. both "symbol" and "underlying_symbol" are present)
    safe_rename = {
        old: new
        for old, new in rename_map.items()
        if old in raw.columns and new not in raw.columns
    }
    df = raw.rename(columns=safe_rename).copy()
    missing = REQUIRED_BARS - set(df.columns)
    if missing:
        raise ValueError(f"行情字段缺失: {sorted(missing)}")

    keep = ["date", "symbol", "open", "high", "low", "close", "volume", "open_interest"]
    if "roll_flag" in df.columns:
        keep.append("roll_flag")
    df = df[keep].copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["symbol"] = df["symbol"].astype(str).str.extract(r"^([A-Za-z]+)", expand=False).fillna(df["symbol"])
    df["symbol"] = df["symbol"].astype(str).str.upper()
    for col in ("open", "high", "low", "close", "volume", "open_interest"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["date", "symbol", "open", "high", "low", "close", "volume", "open_interest"])
    # Contract codes are collapsed to the product code above. When several
    # contracts map to the same (date, symbol), keep the largest-OI row as the
    # dominant contract to avoid duplicate primary keys.
    df = (
        df.sort_values(["date", "symbol", "open_interest"], ascending=[True, True, False])
        .drop_duplicates(["date", "symbol"], keep="first")
        .copy()
    )
    if "roll_flag" not in df.columns:
        df["roll_flag"] = False
    df["roll_flag"] = df["roll_flag"].fillna(False).astype(bool)
    df["freq"] = freq
    return df.sort_values(["symbol", "date"]).reset_index(drop=True)


def _load_daily_bars(symbols: list[str] | None, start: str, end: str) -> pd.DataFrame:
    data_dir = SKILL_DIR / "data" / "pandaai_future_daily"
    if not data_dir.exists():
        raise FileNotFoundError("未提供 --input-parquet/--input-csv，且未找到 data/pandaai_future_daily")
    frames = []
    selected = set(symbols or [])
    for path in sorted(data_dir.glob("*_daily.parquet")):
        symbol = path.stem.split("_", 1)[0].upper()
        if selected and symbol not in selected:
            continue
        frame = pd.read_parquet(path)
        frame["symbol"] = symbol
        frames.append(frame)
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True, sort=False)
    df = normalize_bars(df, "daily")
    return df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))]


def _load_4h_bars(symbols: list[str] | None, start: str, end: str) -> pd.DataFrame:
    data_dir = SKILL_DIR / "data" / "pandaai_bars_4h"
    if not data_dir.exists():
        raise FileNotFoundError("未提供 --input-parquet/--input-csv，且未找到 data/pandaai_bars_4h")
    frames = [pd.read_parquet(path) for path in sorted(data_dir.glob("bars_4h_*.parquet"))]
    if not frames:
        return pd.DataFrame()
    df = normalize_bars(pd.concat(frames, ignore_index=True, sort=False), "4h")
    if symbols:
        df = df[df["symbol"].isin(symbols)]
    return df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))]


def load_bars_from_source(args: argparse.Namespace) -> pd.DataFrame:
    symbols = parse_symbols(args.symbols)
    if args.input_parquet:
        bars = pd.read_parquet(args.input_parquet)
    elif args.input_csv:
        bars = pd.read_csv(args.input_csv)
    elif args.freq == "4h":
        bars = _load_4h_bars(symbols=symbols, start=args.start_date, end=args.end_date)
    else:
        bars = _load_daily_bars(symbols=symbols, start=args.start_date, end=args.end_date)
    bars = normalize_bars(bars, args.freq)
    if symbols:
        bars = bars[bars["symbol"].isin(symbols)]
    return bars[(bars["date"] >= pd.Timestamp(args.start_date)) & (bars["date"] <= pd.Timestamp(args.end_date))]


def _load_packaged_factor_sample(args: argparse.Namespace, windows: list[int]) -> pd.DataFrame:
    candidates = [SKILL_DIR / "数据库.parquet", *sorted(SKILL_DIR.glob("factor_*.parquet"))]
    symbols = parse_symbols(args.symbols)
    frames: list[pd.DataFrame] = []
    for path in candidates:
        if not path.exists():
            continue
        sample = pd.read_parquet(path)
        if "trade_date" in sample.columns and "date" not in sample.columns:
            sample = sample.rename(columns={"trade_date": "date"})
        if "factor_id" not in sample.columns or "date" not in sample.columns:
            continue
        sample = sample.copy()
        sample["factor_id"] = sample["factor_id"].astype(str)
        sample = sample[sample["factor_id"].str.startswith(FACTOR_ID_PREFIX)]
        if sample.empty:
            continue
        if "freq" not in sample.columns:
            sample["freq"] = sample["factor_id"].str.extract(r"^OIPD_([^_]+)_", expand=False)
        if "window" not in sample.columns:
            sample["window"] = pd.to_numeric(sample["factor_id"].str.extract(r"_(\d+)$", expand=False), errors="coerce")
        sample["date"] = pd.to_datetime(sample["date"], errors="coerce")
        sample["symbol"] = sample["symbol"].astype(str).str.upper()
        sample = sample[
            sample["freq"].eq(args.freq)
            & sample["window"].isin(windows)
            & sample["date"].between(pd.Timestamp(args.start_date), pd.Timestamp(args.end_date))
        ]
        if symbols:
            sample = sample[sample["symbol"].isin(symbols)]
        if sample.empty:
            continue
        if "raw_signal" not in sample.columns:
            sample["raw_signal"] = sample["factor_value"]
        if "rank" not in sample.columns:
            sample["rank"] = pd.NA
        for col in OUTPUT_COLUMNS:
            if col not in sample.columns:
                sample[col] = pd.NA
        frames.append(sample[OUTPUT_COLUMNS])
    if not frames:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    return pd.concat(frames, ignore_index=True, sort=False).sort_values(["symbol", "freq", "window", "date"]).reset_index(drop=True)


def _compute_symbol_window(group: pd.DataFrame, freq: str, window: int) -> pd.DataFrame:
    work = group.sort_values("date").copy()
    close = pd.to_numeric(work["close"], errors="coerce")
    oi = pd.to_numeric(work["open_interest"], errors="coerce")
    high = pd.to_numeric(work["high"], errors="coerce")
    low = pd.to_numeric(work["low"], errors="coerce")

    price_ret = close.pct_change(window)
    oi_ret = oi.pct_change(window)
    price_z = _rolling_zscore(price_ret)
    oi_z = _rolling_zscore(oi_ret)
    # Second finite difference of OI return; this is an approximation of OI
    # rate acceleration, not an exact continuous second derivative.
    oi_accel = oi_ret.diff().diff()
    oi_accel_z = _rolling_zscore(oi_accel)
    volatility = ((high - low) / close.replace(0.0, np.nan)).rolling(20, min_periods=5).mean()
    vol_z = _rolling_zscore(volatility, lookback=80)
    vol_gate = (1.0 / (1.0 + vol_z.clip(lower=0.0).fillna(0.0))).clip(0.25, 1.0)

    divergence = price_z - oi_z
    withdraw = oi_ret.lt(0).astype(float)
    sign_price = np.sign(price_ret.fillna(0.0))
    oi_rise_decay = 0.30 + 0.70 * withdraw
    # OIPD is mainly a liquidation/short-cover signal. When OI rises, new
    # participation confirms the move rather than proving withdrawal, so all
    # directional components are reduced to 30% instead of firing at half size.
    signal_s1 = -np.sign(divergence.fillna(0.0)) * divergence.abs() * oi_rise_decay
    signal_s2 = -price_z * oi_rise_decay
    signal_s3 = -sign_price * oi_accel_z.abs() * oi_rise_decay
    raw_signal = (
        0.60 * signal_s1  # primary OI-price divergence carries the economic direction
        + 0.25 * signal_s2  # price reversal confirms liquidation/covering pressure
        + 0.15 * signal_s3  # OI acceleration captures faster withdrawal regimes
    )
    signal_vol_gated = _tanh_clip(raw_signal * vol_gate)

    out = pd.DataFrame(
        {
            "date": work["date"],
            "symbol": work["symbol"],
            "freq": freq,
            "window": window,
            "raw_signal": raw_signal,
            "factor_value": raw_signal * vol_gate,
            "signal_oi_accel": _tanh_clip(signal_s3),
            "signal_vol_gated": signal_vol_gated,
        }
    )
    return out


def calculate_factor(
    bars: pd.DataFrame,
    freq: str,
    windows: list[int] | None = None,
) -> pd.DataFrame:
    if freq not in DEFAULT_WINDOWS:
        raise ValueError("--freq 仅支持 4h 或 daily")
    selected_windows = windows or DEFAULT_WINDOWS[freq]
    work = normalize_bars(bars, freq) if "freq" not in bars.columns else bars.copy()
    work["freq"] = freq
    if work.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    frames = [
        _compute_symbol_window(group, freq=freq, window=window)
        for window in selected_windows
        for _, group in work.groupby("symbol", sort=True)
    ]
    out = pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame(columns=OUTPUT_COLUMNS)
    if out.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    out["signal_cs"] = (
        out.groupby(["date", "freq", "window"], sort=False)["factor_value"]
        .transform(lambda x: x.rank(pct=True, method="average") * 2.0 - 1.0)
        .fillna(0.0)
    )
    out["factor_value"] = (
        0.85 * out["factor_value"].fillna(0.0)  # time-series OIPD core signal
        + 0.15 * out["signal_cs"].fillna(0.0)  # cross-sectional dislocation enhancement
    )
    out["signal"] = _tanh_clip(out["factor_value"])
    out["factor_id"] = FACTOR_ID_PREFIX + "_" + out["freq"].astype(str) + "_" + out["window"].astype(str)
    out["factor_name"] = FACTOR_NAME_PREFIX + "-" + out["freq"].astype(str) + "-" + out["window"].astype(str)
    out["score"] = ((out["signal"] + 1.0) * 50.0).clip(0.0, 100.0).round(6)
    out["rank"] = (
        out.groupby(["date", "freq", "window"], sort=False)["factor_value"]
        .rank(ascending=False, method="first")
        .astype("Int64")
    )
    out["confidence"] = out["signal"].abs().clip(0.0, 1.0).round(6)
    out["data_version"] = DATA_VERSION
    for col in OUTPUT_COLUMNS:
        if col not in out.columns:
            out[col] = pd.NA
    return out[OUTPUT_COLUMNS].sort_values(["symbol", "freq", "window", "date"]).reset_index(drop=True)


def write_output(factor: pd.DataFrame, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix.lower() == ".csv":
        factor.to_csv(output, index=False)
    else:
        factor.to_parquet(output, index=False)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="计算 OI背离 V4.6 期货时序/截面增强因子")
    parser.add_argument("--freq", choices=["4h", "daily"], default="daily")
    parser.add_argument("--start-date", default="2020-02-01")
    parser.add_argument("--end-date", default="2026-06-30")
    parser.add_argument("--symbols", default="", help="逗号分隔品种；默认读取数据源内全部品种")
    parser.add_argument("--windows", default="", help="逗号分隔窗口；4h 默认 2，daily 默认 5")
    parser.add_argument("--input-parquet", default="", help="可选：读取本地 Parquet 原始行情")
    parser.add_argument("--input-csv", default="", help="可选：读取本地 CSV 原始行情")
    parser.add_argument("--output", default="", help="输出因子 parquet/csv 路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    windows = parse_windows(args.windows, args.freq)
    replayed_sample = False
    try:
        bars = load_bars_from_source(args)
        if bars.empty and not args.input_parquet and not args.input_csv:
            factor = _load_packaged_factor_sample(args, windows)
            replayed_sample = True
        else:
            factor = calculate_factor(bars, args.freq, windows)
    except FileNotFoundError:
        if args.input_parquet or args.input_csv:
            raise
        factor = _load_packaged_factor_sample(args, windows)
        replayed_sample = True
    if factor.empty:
        raise RuntimeError("因子结果为空，请检查行情区间、字段或 OI 数据覆盖")

    output = Path(args.output or f"factor_oipd_v4_6_{args.freq}.parquet")
    write_output(factor, output)
    summary: dict[str, Any] = {
        "factor_id_prefix": FACTOR_ID_PREFIX,
        "factor_name_prefix": FACTOR_NAME_PREFIX,
        "data_version": DATA_VERSION,
        "freq": args.freq,
        "windows": windows,
        "rows": int(len(factor)),
        "start": str(pd.to_datetime(factor["date"]).min()),
        "end": str(pd.to_datetime(factor["date"]).max()),
        "symbols": int(factor["symbol"].nunique()),
        "output": str(output),
        "source": "packaged factor sample" if replayed_sample else "computed from bars",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
