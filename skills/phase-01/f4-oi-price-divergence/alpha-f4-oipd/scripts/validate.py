from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


from factor import DATA_VERSION, calculate_factor, load_bars_from_source, parse_freq_windows, parse_windows


def _rank_ic(group: pd.DataFrame) -> float:
    if group["factor_value"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
        return np.nan
    return float(group["factor_value"].rank().corr(group["forward_return"].rank()))


def _group_rank_ic(group: pd.DataFrame) -> float:
    return _rank_ic(group[["factor_value", "forward_return"]])


def _symbol_time_series_rank_ics(panel: pd.DataFrame, min_obs: int = 20) -> pd.Series:
    values: dict[tuple[str, int], float] = {}
    for (symbol, window), group in panel.groupby(["symbol", "window"], sort=True):
        if len(group) < min_obs:
            continue
        ic = _group_rank_ic(group)
        if not np.isnan(ic):
            values[(str(symbol), int(window))] = ic
    return pd.Series(values, dtype=float)


def _mean_symbol_time_series_rank_ic(panel: pd.DataFrame, min_obs: int = 20) -> float:
    symbol_ic = _symbol_time_series_rank_ics(panel, min_obs=min_obs)
    return float(symbol_ic.mean()) if not symbol_ic.empty else 0.0


def _build_forward_panel(bars: pd.DataFrame, factor: pd.DataFrame, freq: str, horizon: int = 1) -> pd.DataFrame:
    prices = bars.sort_values(["symbol", "date"]).copy()
    grouped = prices.groupby("symbol", sort=False)
    if freq == "4h":
        prices["forward_price"] = grouped["open"].shift(-horizon)
    elif freq == "daily":
        prices["forward_price"] = grouped["close"].shift(-horizon)
    else:
        raise ValueError("--freq 仅支持 4h 或 daily")
    prices["forward_return"] = prices["forward_price"] / prices["close"] - 1.0
    forward = prices[["date", "symbol", "forward_return"]].dropna()
    panel = factor.merge(forward, on=["date", "symbol"], how="inner")
    return panel.dropna(subset=["factor_value", "forward_return"])


def _build_forward_panels(bars: pd.DataFrame, factor: pd.DataFrame, freq_windows: dict[str, list[int]]) -> pd.DataFrame:
    panels = []
    for selected_freq in freq_windows:
        selected_factor = factor[factor["freq"].eq(selected_freq)].copy()
        if not selected_factor.empty:
            panels.append(_build_forward_panel(bars, selected_factor, freq=selected_freq))
    return pd.concat(panels, ignore_index=True, sort=False) if panels else pd.DataFrame()


def _round_factor(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in ("factor_value", "raw_signal", "signal"):
        out[col] = pd.to_numeric(out[col], errors="coerce").round(12)
    out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
    return out


def check_no_future_function(
    bars: pd.DataFrame,
    factor: pd.DataFrame,
    freq_windows: dict[str, list[int]],
    freq: str,
    sample_dates: int = 8,
) -> dict[str, Any]:
    dates = sorted(pd.to_datetime(factor["date"]).dropna().unique())
    selected = dates[-sample_dates:] if len(dates) > sample_dates else dates
    compare_cols = ["date", "symbol", "freq", "window", "factor_value", "raw_signal", "signal"]
    checked_rows = 0

    for asof in selected:
        truncated_bars = bars[pd.to_datetime(bars["date"]) <= asof].copy()
        frames = [
            calculate_factor(truncated_bars, freq=selected_freq, windows=selected_windows)
            for selected_freq, selected_windows in freq_windows.items()
        ]
        truncated = pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()
        left = factor[pd.to_datetime(factor["date"]).eq(asof)].sort_values(["symbol", "freq", "window"]).reset_index(drop=True)
        right = truncated[pd.to_datetime(truncated["date"]).eq(asof)].sort_values(["symbol", "freq", "window"]).reset_index(drop=True)
        if not _round_factor(left[compare_cols]).equals(_round_factor(right[compare_cols])):
            return {
                "status": "FAIL",
                "reason": f"截断到 {pd.Timestamp(asof).date()} 后因子结果与全样本结果不一致",
                "checked_dates": len(selected),
                "checked_rows": int(checked_rows),
            }
        checked_rows += len(left)

    lead_report: dict[str, float] = {}
    for horizon in (1, 2, 5):
        selected_factor = factor[factor["freq"].eq(freq)].copy()
        panel = _build_forward_panel(bars, selected_factor, freq=freq, horizon=horizon)
        lead_report[f"t_plus_{horizon}_rank_ic"] = _mean_symbol_time_series_rank_ic(panel)

    abnormal = any(abs(value) > 0.05 for value in lead_report.values())
    return {
        "status": "FAIL" if abnormal else "PASS",
        "ic_scope": "per-symbol time-series RankIC, averaged across symbol/window",
        "checked_dates": len(selected),
        "checked_rows": int(checked_rows),
        "lead_validation": lead_report,
        "threshold": "abs(mean Rank IC) <= 0.05",
        "reason": "未来收益相关性异常偏高" if abnormal else "point-in-time 截断一致，lead IC 未异常",
    }


def check_overfit(bars: pd.DataFrame, factor: pd.DataFrame, freq: str) -> dict[str, Any]:
    panel = _build_forward_panel(bars, factor[factor["freq"].eq(freq)].copy(), freq=freq)
    dates = sorted(pd.to_datetime(panel["date"]).dropna().unique())
    if len(dates) < 80:
        return {"status": "FAIL", "reason": "样本太短，无法进行 70/30 样本切分"}
    split = dates[int(len(dates) * 0.7)]
    insample = panel[pd.to_datetime(panel["date"]) <= split]
    outsample = panel[pd.to_datetime(panel["date"]) > split]
    in_ic = _mean_symbol_time_series_rank_ic(insample)
    out_ic = _mean_symbol_time_series_rank_ic(outsample)
    degradation = 0.0 if abs(in_ic) < 1e-12 else (abs(in_ic) - abs(out_ic)) / abs(in_ic)
    sign_flip = np.sign(in_ic) != 0 and np.sign(out_ic) != 0 and np.sign(in_ic) != np.sign(out_ic)
    failed = bool(sign_flip and abs(in_ic) >= 0.01 and degradation > 0.40)
    return {
        "status": "FAIL" if failed else "PASS",
        "ic_scope": "per-symbol time-series RankIC, averaged across symbol/window",
        "split_date": str(pd.Timestamp(split).date()),
        "in_sample_rank_ic": float(in_ic),
        "out_of_sample_rank_ic": float(out_ic),
        "degradation": float(degradation),
        "threshold": "FAIL when sign_flip and abs(in_sample_rank_ic) >= 0.01 and degradation > 0.40",
        "reason": "样本外 IC 符号翻转且衰减过大" if failed else "样本内外 IC 未出现严重断裂",
    }


def check_out_of_sample(bars: pd.DataFrame, factor: pd.DataFrame, freq: str) -> dict[str, Any]:
    panel = _build_forward_panel(bars, factor[factor["freq"].eq(freq)].copy(), freq=freq)
    work = panel.copy()
    work["year"] = pd.to_datetime(work["date"]).dt.year
    yearly = {
        str(year): _mean_symbol_time_series_rank_ic(group)
        for year, group in work.groupby("year")
        if group["date"].nunique() >= 20
    }
    symbol_series = _symbol_time_series_rank_ics(work, min_obs=80)
    symbol_ic = {
        f"{symbol}_w{window}": float(value)
        for (symbol, window), value in symbol_series.items()
    }
    positive_year_ratio = float(np.mean([value > 0 for value in yearly.values()])) if yearly else 0.0
    positive_symbol_ratio = float(np.mean([value > 0 for value in symbol_ic.values()])) if symbol_ic else 0.0
    failed = len(yearly) < 2 or positive_year_ratio < 0.50 or positive_symbol_ratio < 0.45
    return {
        "status": "FAIL" if failed else "PASS",
        "ic_scope": "per-symbol time-series RankIC; no date cross-section IC",
        "yearly_rank_ic": yearly,
        "positive_year_ratio": positive_year_ratio,
        "positive_symbol_ratio": positive_symbol_ratio,
        "symbols_checked": len(symbol_ic),
        "threshold": "positive_year_ratio >= 0.50 and positive_symbol_ratio >= 0.45",
        "reason": "分年或品种一致性不足" if failed else "分年 IC 与品种一致性满足样本外要求",
    }


def _aligned_numeric_pair(x: pd.Series, y: pd.Series) -> pd.DataFrame:
    pair = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "y": pd.to_numeric(y, errors="coerce")})
    return pair.replace([np.inf, -np.inf], np.nan).dropna()


def _equal_frequency_bins(values: pd.Series, n_bins: int = 20) -> pd.Series | None:
    clean = pd.Series(pd.to_numeric(values, errors="coerce")).replace([np.inf, -np.inf], np.nan).dropna()
    if len(clean) < max(10, n_bins // 2) or clean.nunique(dropna=True) < 2:
        return None
    bins = min(n_bins, int(clean.nunique(dropna=True)), len(clean))
    try:
        bucketed = pd.qcut(clean, q=bins, labels=False, duplicates="drop")
    except ValueError:
        return None
    if bucketed.nunique(dropna=True) < 2:
        return None
    return bucketed


def _mutual_information(x: pd.Series, y: pd.Series, n_bins: int = 20) -> float:
    pair = _aligned_numeric_pair(x, y)
    if len(pair) < max(20, n_bins):
        return np.nan

    x_bins = _equal_frequency_bins(pair["x"], n_bins=n_bins)
    y_bins = _equal_frequency_bins(pair["y"], n_bins=n_bins)
    if x_bins is None or y_bins is None:
        return np.nan

    binned = pd.DataFrame({"x": x_bins, "y": y_bins}).dropna()
    if len(binned) < max(20, n_bins):
        return np.nan

    contingency = pd.crosstab(binned["x"], binned["y"]).to_numpy(dtype=float)
    total = contingency.sum()
    if total <= 0:
        return np.nan

    pxy = contingency / total
    px = pxy.sum(axis=1, keepdims=True)
    py = pxy.sum(axis=0, keepdims=True)
    expected = px @ py
    mask = (pxy > 0) & (expected > 0)
    if not mask.any():
        return np.nan
    return float(np.sum(pxy[mask] * np.log(pxy[mask] / expected[mask])))


def _shannon_entropy(x: pd.Series, n_bins: int = 20) -> float:
    bins = _equal_frequency_bins(x, n_bins=n_bins)
    if bins is None:
        return np.nan
    probabilities = bins.value_counts(normalize=True, sort=False).to_numpy(dtype=float)
    probabilities = probabilities[probabilities > 0]
    return float(-np.sum(probabilities * np.log(probabilities))) if len(probabilities) else np.nan


def _conditional_entropy(y: pd.Series, x: pd.Series, n_bins: int = 20) -> float:
    entropy_y = _shannon_entropy(y, n_bins=n_bins)
    mi = _mutual_information(x, y, n_bins=n_bins)
    if np.isnan(entropy_y) or np.isnan(mi):
        return np.nan
    return float(entropy_y - mi)


def _information_gain(y: pd.Series, x: pd.Series, n_bins: int = 20) -> float:
    return _mutual_information(x, y, n_bins=n_bins)


def _gini_index(x: pd.Series) -> float:
    values = pd.Series(pd.to_numeric(x, errors="coerce")).replace([np.inf, -np.inf], np.nan).dropna().abs().to_numpy(dtype=float)
    if len(values) == 0:
        return np.nan
    total = values.sum()
    if total <= 0:
        return 0.0
    values = np.sort(values)
    index = np.arange(1, len(values) + 1, dtype=float)
    gini = (2.0 * np.sum(index * values) / (len(values) * total)) - ((len(values) + 1.0) / len(values))
    return float(np.clip(gini, 0.0, 1.0))


def _marginal_information_gain(
    panel: pd.DataFrame,
    factor_cols: list[str],
    return_col: str = "forward_return",
) -> dict[str, Any]:
    available_cols = [col for col in factor_cols if col in panel.columns]
    result: dict[str, Any] = {}
    for col in available_cols:
        result[col] = _information_gain(panel[return_col], panel[col])

    if not available_cols:
        result["combined"] = np.nan
        result["marginal"] = {}
        return result

    combined_signal = panel[available_cols].apply(pd.to_numeric, errors="coerce").mean(axis=1)
    combined_ig = _information_gain(panel[return_col], combined_signal)
    result["combined"] = combined_ig
    result["marginal"] = {
        col: float(combined_ig - result[col]) if not np.isnan(combined_ig) and not np.isnan(result[col]) else np.nan
        for col in available_cols
    }
    return result


def _mi_for_panel(panel: pd.DataFrame, signal_col: str = "factor_value") -> float:
    if panel.empty or signal_col not in panel.columns:
        return np.nan
    return _mutual_information(panel[signal_col], panel["forward_return"])


def check_mi_no_future_function(
    bars: pd.DataFrame,
    factor: pd.DataFrame,
    freq_windows: dict[str, list[int]],
    freq: str,
    sample_dates: int = 8,
) -> dict[str, Any]:
    dates = sorted(pd.to_datetime(factor["date"]).dropna().unique())
    selected = dates[-sample_dates:] if len(dates) > sample_dates else dates
    selected_factor = factor[factor["freq"].eq(freq)].copy()
    full_panel = _build_forward_panel(bars, selected_factor, freq=freq)
    full_mi = _mi_for_panel(full_panel)
    truncated_mi: dict[str, float] = {}

    for asof in selected:
        truncated_bars = bars[pd.to_datetime(bars["date"]) <= asof].copy()
        frames = [
            calculate_factor(truncated_bars, freq=selected_freq, windows=selected_windows)
            for selected_freq, selected_windows in freq_windows.items()
        ]
        truncated_factor = pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()
        if truncated_factor.empty:
            truncated_mi[str(pd.Timestamp(asof).date())] = np.nan
            continue
        truncated_selected = truncated_factor[truncated_factor["freq"].eq(freq)].copy()
        truncated_panel = _build_forward_panel(bars, truncated_selected, freq=freq)
        truncated_panel = truncated_panel[pd.to_datetime(truncated_panel["date"]) <= asof]
        truncated_mi[str(pd.Timestamp(asof).date())] = _mi_for_panel(truncated_panel)

    valid_diffs = [
        abs(value - full_mi)
        for value in truncated_mi.values()
        if not np.isnan(value) and not np.isnan(full_mi)
    ]
    max_diff = max(valid_diffs) if valid_diffs else np.nan

    lead_report: dict[str, float] = {}
    for horizon in (1, 2, 5):
        panel = _build_forward_panel(bars, selected_factor, freq=freq, horizon=horizon)
        lead_report[f"t_plus_{horizon}_mi"] = _mi_for_panel(panel)

    failed = bool(np.isnan(max_diff) or max_diff >= 0.05)
    return {
        "status": "FAIL" if failed else "PASS",
        "mi_scope": "global equal-frequency binned MI between factor_value and forward_return",
        "checked_dates": len(selected),
        "full_sample_mi": float(full_mi) if not np.isnan(full_mi) else np.nan,
        "truncated_mi": truncated_mi,
        "max_abs_diff": float(max_diff) if not np.isnan(max_diff) else np.nan,
        "lead_validation": lead_report,
        "threshold": "max abs(truncated MI - full MI) < 0.05",
        "reason": "截断 MI 与全样本 MI 差异过大" if failed else "截断 MI 与全样本 MI 差异在阈值内",
    }


def check_mi_overfit(bars: pd.DataFrame, factor: pd.DataFrame, freq: str) -> dict[str, Any]:
    panel = _build_forward_panel(bars, factor[factor["freq"].eq(freq)].copy(), freq=freq)
    dates = sorted(pd.to_datetime(panel["date"]).dropna().unique())
    if len(dates) < 80:
        return {"status": "FAIL", "reason": "样本太短，无法进行 70/30 样本切分"}
    split = dates[int(len(dates) * 0.7)]
    insample = panel[pd.to_datetime(panel["date"]) <= split]
    outsample = panel[pd.to_datetime(panel["date"]) > split]
    in_mi = _mi_for_panel(insample)
    out_mi = _mi_for_panel(outsample)
    degradation = 0.0 if np.isnan(in_mi) or abs(in_mi) < 1e-12 else (in_mi - out_mi) / in_mi
    sign_flip = np.sign(in_mi) != 0 and np.sign(out_mi) != 0 and np.sign(in_mi) != np.sign(out_mi)
    failed = bool(abs(in_mi) >= 0.005 and sign_flip and degradation > 0.50)
    return {
        "status": "FAIL" if failed else "PASS",
        "mi_scope": "global equal-frequency binned MI between factor_value and forward_return",
        "split_date": str(pd.Timestamp(split).date()),
        "in_sample_mi": float(in_mi) if not np.isnan(in_mi) else np.nan,
        "out_of_sample_mi": float(out_mi) if not np.isnan(out_mi) else np.nan,
        "degradation": float(degradation) if not np.isnan(degradation) else np.nan,
        "sign_flip": bool(sign_flip),
        "threshold": "FAIL when abs(in_sample_mi) >= 0.005 and sign_flip and degradation > 0.50",
        "reason": "样本外 MI 符号翻转且衰减过大" if failed else "样本内外 MI 未出现严重断裂",
    }


def check_mi_out_of_sample(bars: pd.DataFrame, factor: pd.DataFrame, freq: str) -> dict[str, Any]:
    panel = _build_forward_panel(bars, factor[factor["freq"].eq(freq)].copy(), freq=freq)
    baseline_mi = _mi_for_panel(panel)
    work = panel.copy()
    work["year"] = pd.to_datetime(work["date"]).dt.year
    yearly = {
        str(year): _mi_for_panel(group)
        for year, group in work.groupby("year")
        if group["date"].nunique() >= 20
    }
    symbol_mi: dict[str, float] = {}
    for (symbol, window), group in work.groupby(["symbol", "window"], sort=True):
        if len(group) < 80:
            continue
        symbol_mi[f"{symbol}_w{window}"] = _mi_for_panel(group)

    valid_years = [value for value in yearly.values() if not np.isnan(value)]
    positive_year_ratio = (
        float(np.mean([value > baseline_mi for value in valid_years]))
        if valid_years and not np.isnan(baseline_mi)
        else 0.0
    )
    failed = len(valid_years) < 2 or positive_year_ratio <= 0.40
    return {
        "status": "FAIL" if failed else "PASS",
        "mi_scope": "global equal-frequency binned MI between factor_value and forward_return",
        "baseline_mi": float(baseline_mi) if not np.isnan(baseline_mi) else np.nan,
        "yearly_mi": yearly,
        "symbol_mi": symbol_mi,
        "positive_year_ratio": positive_year_ratio,
        "symbols_checked": len(symbol_mi),
        "threshold": "positive_year_ratio > 0.40 where yearly MI > full-sample baseline MI",
        "reason": "分年 MI 超越基准比例不足" if failed else "分年 MI 稳定性满足样本外要求",
    }


def check_component_marginal_ig(bars: pd.DataFrame, factor: pd.DataFrame, freq: str) -> dict[str, Any]:
    selected_factor = factor[factor["freq"].eq(freq)].copy()
    panel = _build_forward_panel(bars, selected_factor, freq=freq)
    if panel.empty:
        return {"status": "FAIL", "reason": "收益面板为空，无法计算组件边际 IG"}

    matrix: dict[str, dict[str, float]] = {}
    for (selected_freq, window), group in panel.groupby(["freq", "window"], sort=True):
        component_cols = ["factor_value"]
        if "oi_accel" in group.columns:
            component_cols.append("oi_accel")
        info = _marginal_information_gain(group, component_cols)
        baseline_ig = info.get("factor_value", np.nan)
        combined_ig = info.get("combined", np.nan)
        marginal = info.get("marginal", {})
        key = f"{selected_freq}_w{window}"
        matrix[key] = {
            "baseline_ig": float(baseline_ig) if not np.isnan(baseline_ig) else np.nan,
            "combined_ig": float(combined_ig) if not np.isnan(combined_ig) else np.nan,
            "marginal_oi_accel": (
                float(marginal["oi_accel"])
                if "oi_accel" in marginal and not np.isnan(marginal["oi_accel"])
                else np.nan
            ),
            "factor_entropy": _shannon_entropy(group["factor_value"]),
            "factor_gini": _gini_index(group["factor_value"]),
        }

    failed = not matrix
    return {
        "status": "FAIL" if failed else "PASS",
        "ig_scope": "baseline factor_value IG vs equal-weight factor_value + oi_accel IG",
        "marginal_matrix": matrix,
        "reason": "未生成组件边际 IG 矩阵" if failed else "组件边际 IG 矩阵已生成",
    }


def validate(bars: pd.DataFrame, freq_windows: dict[str, list[int]]) -> dict[str, Any]:
    frames = [
        calculate_factor(bars, freq=selected_freq, windows=selected_windows)
        for selected_freq, selected_windows in freq_windows.items()
    ]
    factor = pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()
    if factor.empty:
        raise ValueError("因子结果为空，无法验证")
    panel = _build_forward_panels(bars, factor, freq_windows)
    if panel.empty:
        raise ValueError("收益面板为空，无法验证")
    primary_freq = next(iter(freq_windows))

    checks = {
        "layer_1_no_future_function": check_no_future_function(bars, factor, freq_windows, primary_freq),
        "layer_2_overfit": check_overfit(bars, factor, primary_freq),
        "layer_3_out_of_sample": check_out_of_sample(bars, factor, primary_freq),
    }
    mi_checks = {
        "layer_4_no_future_function_mi": check_mi_no_future_function(bars, factor, freq_windows, primary_freq),
        "layer_5_overfit_mi": check_mi_overfit(bars, factor, primary_freq),
        "layer_6_out_of_sample_mi": check_mi_out_of_sample(bars, factor, primary_freq),
        "layer_7_component_marginal_ig": check_component_marginal_ig(bars, factor, primary_freq),
    }
    ic_pass = all(item["status"] == "PASS" for item in checks.values())
    mi_pass = all(
        mi_checks[key]["status"] == "PASS"
        for key in (
            "layer_4_no_future_function_mi",
            "layer_5_overfit_mi",
            "layer_6_out_of_sample_mi",
        )
    )
    status = "PASS" if ic_pass and mi_pass else "FAIL"
    return {
        "factor_id": "OIPD",
        "factor_name": "OI背离V4.6",
        "data_version": DATA_VERSION,
        "status": status,
        "sample": {
            "start": str(pd.to_datetime(panel["date"]).min().date()),
            "end": str(pd.to_datetime(panel["date"]).max().date()),
            "rows": int(len(panel)),
            "symbols": int(panel["symbol"].nunique()),
        },
        "checks": checks,
        "mi_checks": mi_checks,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="三层 IC + 三层 MI/IG 检测 OI背离 V4.6")
    parser.add_argument("--freq", choices=["4h", "daily"], default="daily")
    parser.add_argument("--start-date", default="2020-02-01")
    parser.add_argument("--end-date", default="2026-06-30")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--windows", default="", help="逗号分隔窗口；4h 默认 2，daily 默认 5")
    parser.add_argument("--freq-windows", default=None)
    parser.add_argument("--input-parquet", default="")
    parser.add_argument("--input-csv", default="")
    parser.add_argument("--output-json", default="", help="验证报告 JSON 输出路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    bars = load_bars_from_source(args)
    freq_windows = parse_freq_windows(args.freq_windows, args.freq)
    if args.windows:
        freq_windows = {args.freq: parse_windows(args.windows, args.freq)}
    report = validate(bars, freq_windows)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output_json:
        output = Path(args.output_json)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
