from __future__ import annotations

import os

import pandas as pd

from factor import calculate_factor, load_limit_up_break_data


# 单日因子按 v3 决策只跑一日，回测需要外层枚举多个交易日。
# 默认列表可被环境变量 PANDA_DATA_BACKTEST_DATES 覆盖（逗号分隔，YYYY-MM-DD）。
DEFAULT_DATES = [
    "2026-05-22",
    "2026-05-25",
    "2026-05-26",
    "2026-05-27",
    "2026-05-28",
]

# 时序样本外切分比例：前 70% 为 train（IS），后 30% 为 test（OOS）。
# 若窗口太短无法严格切分，OOS 段会退化为最后一个交易日。
OOS_SPLIT_RATIO = 0.7


def pearson_ic(x: pd.DataFrame) -> float:
    return float(x["factor_value"].corr(x["forward_return"]))


def rank_ic(x: pd.DataFrame) -> float:
    factor_rank = x["factor_value"].rank(method="average")
    return_rank = x["forward_return"].rank(method="average")
    return float(factor_rank.corr(return_rank))


def build_forward_returns(quotes: pd.DataFrame) -> pd.DataFrame:
    df = quotes.sort_values(["ts_code", "trade_date"]).copy()
    # Signals are formed on date t; evaluation uses t+1 return to avoid same-bar leakage.
    df["next_close"] = df.groupby("ts_code")["close"].shift(-1)
    df["forward_return"] = df["next_close"] / df["close"] - 1
    return df[["trade_date", "ts_code", "forward_return"]].dropna()


def information_ratio(returns: pd.Series) -> float:
    std = returns.std()
    if returns.empty or not std:
        return 0.0
    return float(returns.mean() / std * (252**0.5))


def annualized_return(returns: pd.Series) -> float:
    if returns.empty:
        return 0.0
    cumulative_return = float((1 + returns).prod() - 1)
    years = len(returns) / 252
    if years <= 0:
        return cumulative_return
    return float((1 + cumulative_return) ** (1 / years) - 1)


def _resolve_dates() -> list[str]:
    raw = os.getenv("PANDA_DATA_BACKTEST_DATES")
    if raw:
        return [d.strip() for d in raw.split(",") if d.strip()]
    return DEFAULT_DATES


def _compute_metrics(panel: pd.DataFrame, label: str) -> dict:
    """对一个 panel 子集计算全套指标（IC/ICIR/Rank IC/分层/MDD/换手率）。"""
    if panel.empty:
        return {f"{label}_样本数": 0}

    daily_ic = panel.groupby("trade_date").apply(pearson_ic).dropna()
    daily_rank_ic = panel.groupby("trade_date").apply(rank_ic).dropna()
    ic = float(daily_ic.mean()) if not daily_ic.empty else 0.0
    icir = float(daily_ic.mean() / daily_ic.std()) if len(daily_ic) > 1 and daily_ic.std() else 0.0
    rank_ic_value = float(daily_rank_ic.mean()) if not daily_rank_ic.empty else 0.0
    rank_icir = (
        float(daily_rank_ic.mean() / daily_rank_ic.std())
        if len(daily_rank_ic) > 1 and daily_rank_ic.std()
        else 0.0
    )

    panel = panel.copy()
    try:
        panel["group"] = panel.groupby("trade_date")["factor_value"].transform(
            lambda s: pd.qcut(s.rank(method="first"), 2, labels=["low", "high"])
        )
        group_return = panel.groupby("group", observed=False)["forward_return"].mean().round(6).to_dict()
    except ValueError:
        group_return = {"low": 0.0, "high": 0.0}

    buy_return = panel[panel["signal"] == "buy"].groupby("trade_date")["forward_return"].mean().fillna(0)
    curve = (1 + buy_return).cumprod()
    cumulative_return = float(curve.iloc[-1] - 1) if not curve.empty else 0.0
    drawdown = curve / curve.cummax() - 1
    max_drawdown = float(drawdown.min()) if not drawdown.empty else 0.0
    calmar = cumulative_return / abs(max_drawdown) if max_drawdown else 0.0

    daily_buy = panel[panel["signal"] == "buy"].groupby("trade_date")["ts_code"].apply(set)
    turnover_values = []
    previous = None
    for current in daily_buy:
        if previous is not None:
            union = current | previous
            turnover_values.append(1 - len(current & previous) / len(union) if union else 0)
        previous = current
    turnover = float(sum(turnover_values) / len(turnover_values)) if turnover_values else 0.0

    return {
        f"{label}_IC": round(ic, 6),
        f"{label}_ICIR": round(icir, 6),
        f"{label}_RankIC": round(rank_ic_value, 6),
        f"{label}_RankICIR": round(rank_icir, 6),
        f"{label}_IR": round(information_ratio(buy_return), 6),
        f"{label}_CR": round(calmar, 6),
        f"{label}_ARR(%)": round(annualized_return(buy_return) * 100, 6),
        f"{label}_MDD(%)": round(max_drawdown * 100, 6),
        f"{label}_分层收益": group_return,
        f"{label}_换手率": round(turnover, 6),
        f"{label}_样本数": int(len(panel)),
    }


def run_backtest(dates: list[str] | None = None) -> dict:
    dates = sorted(set(dates or _resolve_dates()))
    if len(dates) < 2:
        raise ValueError("回测至少需要 2 个交易日（用于构造 t→t+1 的 forward return）")

    factor_frames: list[pd.DataFrame] = []
    daily_frames: list[pd.DataFrame] = []
    for d in dates:
        daily_df, minute_df = load_limit_up_break_data(d)
        try:
            factor_df = calculate_factor(daily_df, minute_df, update_time=f"{d}T15:30:00")
        except ValueError:
            factor_df = pd.DataFrame()
        if not factor_df.empty:
            factor_frames.append(factor_df)
        daily_frames.append(daily_df[["trade_date", "ts_code", "close"]])

    if not factor_frames:
        raise ValueError("回测窗口内没有任何炸板回封样本")

    factor_panel = pd.concat(factor_frames, ignore_index=True)
    quotes = pd.concat(daily_frames, ignore_index=True)
    forward = build_forward_returns(quotes)
    panel = factor_panel.merge(forward, on=["trade_date", "ts_code"], how="inner")
    if panel.empty:
        raise ValueError("回测样本为空")

    # ===== 时序样本外切分 =====
    eval_dates = sorted(panel["trade_date"].unique())  # 仅评估期（merge 后剔除了最后一日）
    if len(eval_dates) < 2:
        # 单日评估期无法切分 → IS = OOS = 全样本，给出告警
        is_dates, oos_dates = eval_dates, eval_dates
        oos_warning = "评估期不足 2 日，OOS 退化为全样本（无真正样本外）"
    else:
        cut = max(1, int(len(eval_dates) * OOS_SPLIT_RATIO))
        is_dates = eval_dates[:cut]
        oos_dates = eval_dates[cut:] or [eval_dates[-1]]
        oos_warning = ""

    metrics_full = _compute_metrics(panel, "全样本")
    metrics_is = _compute_metrics(panel[panel["trade_date"].isin(is_dates)], "IS")
    metrics_oos = _compute_metrics(panel[panel["trade_date"].isin(oos_dates)], "OOS")

    summary = {
        "因子": f"{calculate_factor.__module__} ({factor_panel['factor_id'].iloc[0]} {factor_panel['factor_name'].iloc[0]})",
        "回测窗口": f"{dates[0]} ~ {dates[-1]} 共 {len(dates)} 个交易日",
        "IS 区间": f"{is_dates[0]} ~ {is_dates[-1]}（{len(is_dates)} 日）" if is_dates else "空",
        "OOS 区间": f"{oos_dates[0]} ~ {oos_dates[-1]}（{len(oos_dates)} 日）" if oos_dates else "空",
        "OOS 备注": oos_warning or "OK",
        **metrics_full,
        **metrics_is,
        **metrics_oos,
        "评估口径": "因子在 t 日形成，收益使用 t+1 close / t close - 1；正式策略若需要可交易收益，应改用下一可交易价并计入费用滑点。",
    }
    return summary


if __name__ == "__main__":
    metrics = run_backtest()
    for key, value in metrics.items():
        print(f"{key}: {value}")
