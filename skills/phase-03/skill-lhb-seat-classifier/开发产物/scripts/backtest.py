# -*- coding: utf-8 -*-
"""
席位性质 → 未来收益 策略回测引擎（纯 pandas/numpy，无 scipy 依赖）
================================================================
核心问题：龙虎榜上「机构净买入」与「著名游资净买入」，谁更能预示未来上涨？

方法：
  1. 输入：带标签的席位明细（symbol/date/agency/b_value/s_value/category/seat_name）。
  2. 聚合成 (symbol, date) 净额 + 信号（机构净买 / 著名游资净买 / 共振 / 无信号）。
  3. 用日线行情计算未来 T+1/5/10/20 的持有收益。
  4. 分组对比：机构净买组 vs 著名游资净买组 vs 全榜基准 vs 无信号组。
  5. 输出：各组平均收益、胜率、超额、IC（净额 vs 未来收益的秩相关）。

说明：
  - 收益用「复权后的 close 对 close」，不除 100（PandaData close 已是元）。
  - 为避免未来函数，未来收益 = close(t+h)/close(t) - 1，t 为龙虎榜日收盘。
  - IC 用 rank + corrcoef 手工实现 Spearman（无 scipy 依赖）。
"""
from __future__ import annotations

import json
from typing import Any, Optional

import numpy as np
import pandas as pd

import signal_logic as SL

HOLDING_DAYS = [1, 5, 10, 20]


def _spearman(a: np.ndarray, b: np.ndarray) -> float:
    """Spearman 秩相关（纯 numpy）。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    mask = np.isfinite(a) & np.isfinite(b)
    a, b = a[mask], b[mask]
    if len(a) < 3:
        return float("nan")
    ra = pd.Series(a).rank().to_numpy()
    rb = pd.Series(b).rank().to_numpy()
    if ra.std() == 0 or rb.std() == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def _ttest_1samp(x: np.ndarray) -> float:
    """单样本 t 检验的 t 统计量（无 scipy）。"""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) < 2:
        return float("nan")
    mean = x.mean()
    sd = x.std(ddof=1)
    if sd == 0:
        return float("nan")
    return float(mean / (sd / np.sqrt(len(x))))


def _p_from_t(t: float) -> float:
    """由 t 统计量算双尾 p 值（正态近似，大样本下 t→正态）。"""
    from math import erf, sqrt
    if t is None:
        return float("nan")
    if isinstance(t, float) and np.isnan(t):
        return float("nan")
    return float(1.0 - erf(abs(t) / sqrt(2.0)))


def _period_stats(arr) -> dict:
    """一段收益序列的统计摘要：mean/win_rate/t/p/n_valid。"""
    x = np.asarray(arr, dtype=float)
    x = x[np.isfinite(x)]
    n = int(len(x))
    t = _ttest_1samp(x)
    p = _p_from_t(t) if np.isfinite(t) else float("nan")
    return {
        "mean": round(_mean(x), 6),
        "win_rate": round(_win_rate(x), 4),
        "t": round(t, 3) if np.isfinite(t) else None,
        "p": round(p, 4) if np.isfinite(p) else None,
        "n_valid": n,
    }


def _win_rate(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) == 0:
        return float("nan")
    return float((x > 0).mean())


def _mean(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return float(x.mean()) if len(x) else float("nan")


def compute_future_returns(pool: pd.DataFrame, daily: pd.DataFrame,
                           holding_days: list[int] = HOLDING_DAYS) -> pd.DataFrame:
    """给 (symbol, date) 面板挂未来收益列 ret_{h}d。

    daily 需含 symbol/date/close。先按 symbol 排序，shift(-h) 取未来 close。
    """
    if pool is None or pool.empty or daily is None or daily.empty:
        return pool
    cols = ["symbol", "date", "close"] + (["open"] if "open" in daily.columns else [])
    px = daily[cols].copy()
    px["date"] = pd.to_datetime(px["date"])
    px = px.dropna(subset=["close"]).sort_values(["symbol", "date"]).drop_duplicates(
        subset=["symbol", "date"], keep="last")
    if "open" not in px.columns:
        px["open"] = px["close"]  # 缺 open 时用 close 近似（仅防御，真实数据必有 open）

    # 买入价 = T+1 开盘价（龙虎榜 T 日盘后披露，最快可成交在 T+1 开盘；
    # 若用 T 日收盘价买入，则隐含「涨停封板价也能成交」，严重高估短线收益）
    px["buy_open"] = px.groupby("symbol")["open"].shift(-1)

    # 逐 symbol 计算各持有期未来收益：close(T+h) / open(T+1) - 1
    for h in holding_days:
        col = f"ret_{h}d"
        px[col] = px.groupby("symbol")["close"].shift(-h) / px["buy_open"] - 1

    pool = pool.copy()
    pool["date"] = pd.to_datetime(pool["date"])
    merged = pool.merge(px, on=["symbol", "date"], how="left", suffixes=("", "_px"))
    return merged


def group_stats(bt: pd.DataFrame, group_col: str, holding_days: list[int] = HOLDING_DAYS) -> dict:
    """按某分组列统计各持有期收益。"""
    out = {}
    for gname, g in bt.groupby(group_col, sort=False):
        stats = {"n": int(len(g))}
        for h in holding_days:
            c = f"ret_{h}d"
            if c not in g.columns:
                continue
            stats[c] = _period_stats(g[c].to_numpy())
        out[str(gname)] = stats
    return out


def run_backtest(pool: pd.DataFrame, daily: pd.DataFrame,
                 holding_days: list[int] = HOLDING_DAYS) -> dict[str, Any]:
    """完整回测：分组收益 + 超额 + IC。返回可序列化 dict。"""
    if pool is None or pool.empty:
        return {"n": 0, "groups": {}, "ic": {}, "holding_days": holding_days}

    bt = compute_future_returns(pool, daily, holding_days)
    bt = bt[bt["signal_type"] != "无信号"].copy() if "signal_type" in bt.columns else bt

    # 分组：机构净买 / 著名游资净买 / 共振 / 全榜
    groups = {}
    for gname, g in bt.groupby("signal_type", sort=False):
        stats = {"n": int(len(g))}
        for h in holding_days:
            c = f"ret_{h}d"
            if c not in g.columns:
                continue
            stats[c] = _period_stats(g[c].to_numpy())
        groups[str(gname)] = stats

    # 全榜基准（所有上榜股，含无信号）
    all_stats = {"n": int(len(pool))}
    bt_all = compute_future_returns(pool, daily, holding_days)
    for h in holding_days:
        c = f"ret_{h}d"
        if c in bt_all.columns:
            all_stats[c] = _period_stats(bt_all[c].to_numpy())
    groups["全榜基准"] = all_stats

    # 超额（各组 - 全榜基准）
    excess = {}
    base_mean = {h: all_stats.get(f"ret_{h}d", {}).get("mean") for h in holding_days}
    for gname, stats in groups.items():
        if gname == "全榜基准":
            continue
        ex = {}
        for h in holding_days:
            m = stats.get(f"ret_{h}d", {}).get("mean")
            b = base_mean.get(h)
            if m is not None and b is not None and not (isinstance(m, float) and np.isnan(m)) \
               and not (isinstance(b, float) and np.isnan(b)):
                ex[h] = round(m - b, 6)
        excess[gname] = ex

    # IC：各净额因子 vs 未来收益
    ic = {}
    for factor in ["inst_net", "hotmoney_net", "net_buy"]:
        ic[factor] = {}
        for h in holding_days:
            c = f"ret_{h}d"
            if c not in bt_all.columns:
                continue
            arr_f = bt_all[factor].to_numpy()
            arr_r = bt_all[c].to_numpy()
            ic[factor][h] = round(_spearman(arr_f, arr_r), 4)

    return {
        "n": int(len(pool)),
        "n_signal": int(len(bt)),
        "holding_days": holding_days,
        "groups": groups,
        "excess": excess,
        "ic": ic,
    }


def backtest_report_text(result: dict) -> str:
    """回测结果 → 可读文本。"""
    if result.get("n", 0) == 0:
        return "无数据，无法回测。"
    lines = [
        f"样本: 上榜 {result['n']} 股次，有信号 {result.get('n_signal', 0)} 股次",
        f"持有期: {result['holding_days']} 日",
        "收益口径: T+1 开盘价买入（龙虎榜盘后披露，最快次日开盘可成交）→ T+h 收盘卖出",
        "成本提示: 未扣交易成本（A股单边佣金约万2.5 + 卖出印花税千1，短线需再扣约0.15%~0.3%）",
        "显著性: * = p<0.05（|t|≥1.96），无星号 = 统计上不显著", "",
    ]
    for gname, stats in result["groups"].items():
        lines.append(f"【{gname}】 n={stats['n']}")
        for h in result["holding_days"]:
            c = f"ret_{h}d"
            if c in stats:
                s = stats[c]
                t = s.get("t")
                p = s.get("p")
                star = "*" if (p is not None and p < 0.05) else ""
                tstr = f"{t:.3f}" if t is not None else "—"
                pstr = f"{p:.4f}" if p is not None else "—"
                lines.append(f"  T+{h}: 均值 {s['mean']*100:+.2f}%  胜率 {s['win_rate']*100:.1f}%  "
                             f"t={tstr}{star} p={pstr} (n={s['n_valid']})")
        lines.append("")
    lines.append("【超额收益 vs 全榜基准】")
    for gname, ex in result.get("excess", {}).items():
        parts = ", ".join(f"T+{h}:{v*100:+.2f}%" for h, v in ex.items())
        lines.append(f"  {gname}: {parts}")
    lines.append("")
    lines.append("【IC（秩相关，因子值 vs 未来收益）】")
    for factor, d in result.get("ic", {}).items():
        parts = ", ".join(f"T+{h}:{v:+.3f}" for h, v in d.items())
        lines.append(f"  {factor}: {parts}")
    return "\n".join(lines)
