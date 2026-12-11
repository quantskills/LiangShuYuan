"""
涨停炸板回封因子公共模块
A0501 和 A0502 共享的核心逻辑
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv

# 涨停判定容差：所有 close 与 limit_up 的比较一律走 _is_limit_up，禁止使用 ==
LIMIT_UP_TOL = 1e-3

DAILY_REQUIRED = {"trade_date", "ts_code", "close", "limit_up", "amount"}
MINUTE_REQUIRED = {"trade_date", "ts_code", "datetime", "close", "amount"}


def _get_env(name: str) -> str:
    """获取环境变量，若不存在则抛出异常"""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"请先设置环境变量 {name}")
    return value


def _is_limit_up(close: float, limit_up: float, tol: float = LIMIT_UP_TOL) -> bool:
    """判断是否涨停（带容差）"""
    return abs(close - limit_up) < tol


def find_dotenv_file() -> Path | None:
    """从当前目录向上递归查找 .env 文件，避免硬编码层级"""
    current = Path(__file__).resolve().parent
    for _ in range(10):  # 最多向上查找 10 层
        env_file = current / ".env"
        if env_file.exists():
            return env_file
        parent = current.parent
        if parent == current:  # 到达根目录
            break
        current = parent
    return None


def load_env():
    """加载 .env 文件，支持灵活的目录结构"""
    env_file = find_dotenv_file()
    if env_file:
        load_dotenv(env_file)
    else:
        # 尝试默认路径（兼容旧逻辑）
        default_path = Path(__file__).resolve().parents[4] / ".env"
        if default_path.exists():
            load_dotenv(default_path)


def validate_input(daily: Any, minute: Any) -> tuple[pd.DataFrame, pd.DataFrame]:
    """校验输入数据的完整性和类型正确性"""
    daily_df = pd.DataFrame(daily)
    minute_df = pd.DataFrame(minute)
    if daily_df.empty:
        raise ValueError("日线数据不能为空")
    if minute_df.empty:
        raise ValueError("分钟线数据不能为空")

    missing_d = DAILY_REQUIRED - set(daily_df.columns)
    if missing_d:
        raise ValueError(f"日线数据缺少必要字段: {sorted(missing_d)}")
    missing_m = MINUTE_REQUIRED - set(minute_df.columns)
    if missing_m:
        raise ValueError(f"分钟线数据缺少必要字段: {sorted(missing_m)}")

    daily_df = daily_df.copy()
    daily_df["trade_date"] = daily_df["trade_date"].astype(str)
    daily_df["ts_code"] = daily_df["ts_code"].astype(str)
    daily_df["close"] = pd.to_numeric(daily_df["close"], errors="raise")
    daily_df["limit_up"] = pd.to_numeric(daily_df["limit_up"], errors="raise")
    daily_df["amount"] = pd.to_numeric(daily_df["amount"], errors="raise")
    if daily_df["limit_up"].isna().any():
        raise ValueError("limit_up 存在 NaN，无法判定涨停")
    if (daily_df["amount"] <= 0).any():
        raise ValueError("日线 amount 必须大于 0")

    minute_df = minute_df.copy()
    minute_df["trade_date"] = minute_df["trade_date"].astype(str)
    minute_df["ts_code"] = minute_df["ts_code"].astype(str)
    minute_df["datetime"] = pd.to_datetime(minute_df["datetime"]).astype("datetime64[ns]")
    minute_df["close"] = pd.to_numeric(minute_df["close"], errors="raise")
    minute_df["amount"] = pd.to_numeric(minute_df["amount"], errors="raise")

    minute_df = minute_df.sort_values(["ts_code", "datetime"]).reset_index(drop=True)
    return daily_df, minute_df


def _detect_break_recovery(closes: list[float], amounts: list[float], limit_up: float, daily_amount: float):
    """识别炸板回封；若是则返回 (amt_ratio, break_bars)，否则返回 None。

    单次正向扫描，复杂度 O(N)：
      - last_lu_before_i: 在遍历到 i 之前出现过的、最近一根涨停 K 线下标
      - 候选最后涨停点 i 必须满足：bar[i] 涨停 / bar[i-1] 未涨停 / 之前出现过涨停 / i 之后全部涨停
      - 多个候选取下标最大的（即最末一根）
    """
    n = len(closes)
    if n < 2:
        return None

    # 预先求出"从 k 起到末尾是否全部涨停"的最远起点 first_all_lu_tail
    # 即最大的 first_all_lu_tail 使得 closes[first_all_lu_tail..n-1] 全部为涨停
    first_all_lu_tail = n
    for k in range(n - 1, -1, -1):
        if _is_limit_up(closes[k], limit_up):
            first_all_lu_tail = k
        else:
            break
    if first_all_lu_tail >= n:
        return None  # 收盘那一刻不是涨停（不可能进股票池，但保留兜底）

    last_lu_before_i = -1  # 维护"i 之前最近一根涨停 K 线下标"
    chosen_i = -1
    chosen_j = -1

    for i in range(n):
        cur_is_lu = _is_limit_up(closes[i], limit_up)
        if (
            cur_is_lu
            and i >= 1
            and closes[i - 1] < limit_up - LIMIT_UP_TOL
            and last_lu_before_i >= 0           # 之前曾经封板
            and i >= first_all_lu_tail          # i 起到收盘全部涨停
        ):
            chosen_i = i                        # 多候选时取最末一根 → 持续覆盖即可
            chosen_j = last_lu_before_i

        if cur_is_lu:
            last_lu_before_i = i

    if chosen_i < 0:
        return None

    tail_amount = sum(amounts[chosen_i:])
    if daily_amount <= 0:
        return None
    amt_ratio = tail_amount / daily_amount
    break_bars = chosen_i - chosen_j
    return amt_ratio, break_bars
