from __future__ import annotations

import argparse
import math
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv is optional in validation environments.
    def load_dotenv(*_args, **_kwargs):
        return False


def _load_env_from_parents() -> None:
    here = Path(__file__).resolve()
    for parent in (here.parent, *here.parents):
        env_path = parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
            return


_load_env_from_parents()


FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "fund_code": ("fund_code", "etf_code", "ts_code", "symbol", "code"),
    "fund_name": ("fund_name", "name", "security_name", "sec_name"),
    "trade_date": ("trade_date", "date", "trading_date", "biz_date"),
    "exchange": ("exchange", "market", "trade_market"),
    "creation_unit": (
        "unit",
        "creation_unit",
        "creation_redemption_unit",
        "cr_unit",
        "min_unit",
        "unit_shares",
    ),
    "creation_unit_value": (
        "creation_unit_value",
        "creation_unit_amount",
        "basket_nav",
        "creation_redemption_value",
        "unit_value",
    ),
    "iopv_direct": ("unit_nav", "iopv", "nav", "nav_per_unit", "unit_iopv"),
    "cash_component": (
        "cash_component",
        "cash_diff",
        "cash_difference",
        "cash_balance",
        "estimated_cash_component",
    ),
    "creation_status": ("creation_status", "subscription_status", "purchase_status", "apply_status"),
    "redemption_status": ("redemption_status", "redeem_status", "redemption_apply_status"),
    "max_cash_ratio": ("max_cash_ratio", "cash_replace_limit", "cash_substitution_limit"),
    "etf_close": ("etf_close", "close", "close_price", "fund_close", "price"),
    "amount": ("amount", "amt", "turnover", "trading_amount"),
    "volume": ("volume", "vol", "trading_volume"),
    "component_code": (
        "component_code",
        "constituent_code",
        "stock_code",
        "stock_symbol",
        "component_symbol",
        "constituent_symbol",
        "sec_code",
    ),
    "component_name": ("component_name", "stock_name", "constituent_name", "security_name"),
    "quantity": ("quantity", "qty", "shares", "share", "component_qty", "component_amount"),
    "valuation_price": (
        "valuation_price",
        "close",
        "close_price",
        "price",
        "reference_price",
        "ref_price",
        "nav_price",
    ),
    "market_value": ("market_value", "mv", "component_value", "stock_value"),
    "cash_substitute_flag": (
        "cash_substitute_flag",
        "cash_substitution_flag",
        "replace_flag",
        "substitute_flag",
        "cash_replace_flag",
    ),
    "cash_substitute_amount": (
        "cash_substitute_amount",
        "cash_substitution_amount",
        "fixed_substitution_amount",
        "redemption_cash_amount",
        "substitute_amount",
        "replacement_amount",
        "cash_amount",
        "fixed_substitute_amount",
    ),
    "cash_substitute_ratio": (
        "cash_substitute_ratio",
        "cash_substitution_ratio",
        "substitute_ratio",
        "premium_ratio",
        "cash_replace_premium_ratio",
    ),
    "suspend_flag": ("suspend_flag", "is_suspended", "suspended", "trade_status", "halt_flag"),
    "weight": ("weight", "weight_ratio", "component_weight"),
    "component_amount": ("component_amount", "stock_amount", "stock_turnover", "trading_amount", "amount"),
}


@dataclass(frozen=True)
class ScanConfig:
    lookback_days: int = 120
    min_history_days: int = 60
    premium_history_source: str = "provided_premium_history"
    z_threshold: float = 2.0
    cross_border_z_threshold: float = 2.5
    cash_substitution_exclude_ratio: float = 0.05
    min_net_edge_bp: float = 0.0
    iopv_reconciliation_threshold: float = 0.05
    cash_component_includes_substitutions: bool = False
    block_unconfirmed_cash_component_overlap: bool = True
    notional: float = 1_000_000.0
    settlement_days: int = 1
    funding_rate_bp_per_day: float = 0.0
    tax_fee_bp_premium: float = 0.0
    tax_fee_bp_discount: float = 0.0
    quota_penalty_bp: float = 10_000.0
    etf_impact_floor_bp: float = 2.0
    basket_impact_floor_bp: float = 5.0
    impact_eta: float = 10.0
    cash_substitution_penalty_bp_per_100pct: float = 100.0
    cross_border_fx_cost_bp: float = 5.0
    cross_border_keywords: tuple[str, ...] = (
        "QDII",
        "纳指",
        "标普",
        "恒生",
        "港股",
        "海外",
        "跨境",
        "日经",
        "德国",
        "法国",
        "美国",
        "H股",
    )


def _as_frame(data: Any, name: str) -> pd.DataFrame:
    df = pd.DataFrame(data)
    if df.empty:
        raise ValueError(f"{name} 不能为空")
    return df.copy()


def _find_col(df: pd.DataFrame, logical_name: str, required: bool = True) -> str | None:
    aliases = FIELD_ALIASES[logical_name]
    lower_to_original = {str(c).lower(): c for c in df.columns}
    for alias in aliases:
        if alias.lower() in lower_to_original:
            return lower_to_original[alias.lower()]
    if required:
        raise ValueError(f"缺少字段 {logical_name}，可接受别名: {aliases}")
    return None


def _series(df: pd.DataFrame, logical_name: str, required: bool = True, default: Any = None) -> pd.Series:
    col = _find_col(df, logical_name, required=required)
    if col is None:
        return pd.Series([default] * len(df), index=df.index)
    return df[col]


def _to_trade_date(values: pd.Series) -> pd.Series:
    raw = values.astype(str).str.replace("-", "", regex=False).str.slice(0, 8)
    parsed = pd.to_datetime(raw, format="%Y%m%d", errors="coerce")
    fallback = values.astype(str)
    return parsed.dt.strftime("%Y-%m-%d").fillna(fallback)


def _to_numeric(values: pd.Series, name: str, required: bool = False) -> pd.Series:
    out = pd.to_numeric(values, errors="coerce")
    if required and out.isna().any():
        raise ValueError(f"{name} 存在无法转为数值的值")
    return out


def _truthy_flag(value: Any) -> bool:
    if pd.isna(value):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    text = str(value).strip().upper()
    if not text or text in {"0", "N", "NO", "FALSE", "NONE", "NAN", "禁止", "不允许"}:
        return False
    if "禁止" in text or "不允许" in text or "FORBID" in text:
        return False
    return any(token in text for token in ("1", "Y", "YES", "TRUE", "必须", "允许", "现金", "MUST", "CASH", "SUB"))


def _cash_substitution_required(value: Any) -> bool:
    """Return True only for required/actual cash substitution.

    panda_data ETF constituent samples use numeric flag 1 for allowed substitution
    and flag 2 for required substitution. Allowed substitution is a risk hint but
    must not be counted as actual cash substitution ratio.
    """
    if pd.isna(value):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value >= 2
    text = str(value).strip().upper()
    if not text or text in {"0", "N", "NO", "FALSE", "NONE", "NAN", "禁止", "不允许"}:
        return False
    if "禁止" in text or "不允许" in text or "FORBID" in text:
        return False
    if "允许" in text or "ALLOW" in text:
        return False
    return any(token in text for token in ("必须", "强制", "退补", "MUST", "REQUIRED", "MANDATORY"))


def _suspended(value: Any) -> bool:
    if pd.isna(value):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # panda_data 股票字段文档中 trade_status=0 表示不停牌。
        return value != 0
    text = str(value).strip().upper()
    if not text or text in {"0", "正常", "交易", "TRADING", "OPEN", "FALSE", "N"}:
        return False
    return any(token in text for token in ("停", "SUSP", "HALT", "CLOSE"))


def _status_allows(value: Any) -> bool:
    if pd.isna(value):
        return True
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    text = str(value).strip().upper()
    if not text:
        return True
    blocked = ("暂停", "禁止", "不可", "停止", "关闭", "SUSP", "STOP", "FORBID", "CLOSED", "0")
    return not any(token in text for token in blocked)


def _is_cross_border(fund_code: str, fund_name: str, config: ScanConfig) -> bool:
    text = f"{fund_code} {fund_name}".upper()
    return any(keyword.upper() in text for keyword in config.cross_border_keywords)


def _liquidity_cost_bp(order_value: float, daily_amount: float | None, floor_bp: float, eta: float) -> float:
    if order_value <= 0:
        return 0.0
    if daily_amount is None or pd.isna(daily_amount) or daily_amount <= 0:
        return floor_bp + 50.0
    participation = min(max(order_value / daily_amount, 0.0), 1.0)
    return float(floor_bp + eta * math.sqrt(participation))


def normalize_cr(data: Any) -> pd.DataFrame:
    df = _as_frame(data, "申赎清单")
    out = pd.DataFrame(index=df.index)
    out["fund_code"] = _series(df, "fund_code").astype(str)
    out["trade_date"] = _to_trade_date(_series(df, "trade_date"))
    out["fund_name"] = _series(df, "fund_name", required=False, default="").astype(str)
    out["exchange"] = _series(df, "exchange", required=False, default="").astype(str)
    out["creation_unit"] = _to_numeric(_series(df, "creation_unit"), "creation_unit", required=True)
    out["creation_unit_value"] = _to_numeric(
        _series(df, "creation_unit_value", required=False, default=float("nan")),
        "creation_unit_value",
    )
    out["iopv_direct"] = _to_numeric(_series(df, "iopv_direct", required=False, default=float("nan")), "iopv_direct")
    out["cash_component"] = _to_numeric(_series(df, "cash_component", required=False, default=0.0), "cash_component")
    out["creation_allowed"] = _series(df, "creation_status", required=False, default=True).map(_status_allows)
    out["redemption_allowed"] = _series(df, "redemption_status", required=False, default=True).map(_status_allows)
    out["max_cash_ratio"] = _to_numeric(_series(df, "max_cash_ratio", required=False, default=float("nan")), "max_cash_ratio")

    if (out["creation_unit"] <= 0).any():
        raise ValueError("creation_unit 必须大于 0")
    keys = ["trade_date", "fund_code"]
    if out.duplicated(keys).any():
        raise ValueError(f"申赎清单存在重复主键: {keys}")
    return out


def normalize_fund_daily(data: Any) -> pd.DataFrame:
    df = _as_frame(data, "ETF 日线")
    out = pd.DataFrame(index=df.index)
    out["fund_code"] = _series(df, "fund_code").astype(str)
    out["trade_date"] = _to_trade_date(_series(df, "trade_date"))
    out["fund_name"] = _series(df, "fund_name", required=False, default="").astype(str)
    out["exchange"] = _series(df, "exchange", required=False, default="").astype(str)
    out["etf_close"] = _to_numeric(_series(df, "etf_close"), "etf_close", required=True)
    out["etf_amount"] = _to_numeric(_series(df, "amount", required=False, default=float("nan")), "amount")
    out["etf_volume"] = _to_numeric(_series(df, "volume", required=False, default=float("nan")), "volume")

    if (out["etf_close"] <= 0).any():
        raise ValueError("ETF close 必须大于 0")
    keys = ["trade_date", "fund_code"]
    if out.duplicated(keys).any():
        raise ValueError(f"ETF 日线存在重复主键: {keys}")
    return out


def normalize_constituents(data: Any) -> pd.DataFrame:
    df = _as_frame(data, "ETF 成分券")
    out = pd.DataFrame(index=df.index)
    out["fund_code"] = _series(df, "fund_code").astype(str)
    out["trade_date"] = _to_trade_date(_series(df, "trade_date"))
    out["component_code"] = _series(df, "component_code").astype(str)
    out["component_name"] = _series(df, "component_name", required=False, default="").astype(str)
    out["quantity"] = _to_numeric(_series(df, "quantity"), "quantity", required=False)
    out["valuation_price"] = _to_numeric(_series(df, "valuation_price", required=False, default=float("nan")), "valuation_price")
    out["market_value"] = _to_numeric(_series(df, "market_value", required=False, default=float("nan")), "market_value")
    out["cash_substitute_amount"] = _to_numeric(
        _series(df, "cash_substitute_amount", required=False, default=float("nan")),
        "cash_substitute_amount",
    )
    out["cash_substitute_ratio"] = _to_numeric(
        _series(df, "cash_substitute_ratio", required=False, default=float("nan")),
        "cash_substitute_ratio",
    )
    out["is_cash_substitute"] = _series(df, "cash_substitute_flag", required=False, default=False).map(_cash_substitution_required)
    out["is_suspended"] = _series(df, "suspend_flag", required=False, default=False).map(_suspended)
    out["is_cash_substitute"] = out["is_cash_substitute"] | out["is_suspended"]
    out["weight"] = _to_numeric(_series(df, "weight", required=False, default=float("nan")), "weight")
    out["component_amount"] = _to_numeric(_series(df, "component_amount", required=False, default=float("nan")), "component_amount")

    if (out["quantity"].dropna() < 0).any():
        raise ValueError("成分券 quantity 不能为负")
    keys = ["trade_date", "fund_code", "component_code"]
    if out.duplicated(keys).any():
        raise ValueError(f"成分券存在重复主键: {keys}")
    return out


def _history_stats(
    premium_history: pd.DataFrame | None,
    fund_code: str,
    trade_date: str,
    config: ScanConfig,
) -> tuple[float, float, int]:
    if premium_history is None or premium_history.empty:
        return float("nan"), float("nan"), 0
    required = {"fund_code", "trade_date", "premium_bp"}
    missing = required - set(premium_history.columns)
    if missing:
        raise ValueError(f"premium_history 缺少字段: {sorted(missing)}")

    hist = premium_history.copy()
    hist["fund_code"] = hist["fund_code"].astype(str)
    hist["trade_date"] = _to_trade_date(hist["trade_date"])
    hist["premium_bp"] = pd.to_numeric(hist["premium_bp"], errors="coerce")
    hist = hist[(hist["fund_code"] == fund_code) & (hist["trade_date"] < trade_date)]
    hist = hist.dropna(subset=["premium_bp"]).sort_values("trade_date").tail(config.lookback_days)
    if len(hist) < config.min_history_days:
        return float("nan"), float("nan"), int(len(hist))
    mean = float(hist["premium_bp"].mean())
    std = float(hist["premium_bp"].std(ddof=1))
    if not std:
        return mean, std, int(len(hist))
    return mean, std, int(len(hist))


def _premium_zscore(
    premium_history: pd.DataFrame | None,
    fund_code: str,
    trade_date: str,
    premium_bp: float,
    config: ScanConfig,
) -> tuple[float, float, float, int]:
    mean, std, count = _history_stats(premium_history, fund_code, trade_date, config)
    if pd.isna(mean) or pd.isna(std) or not std:
        return float("nan"), mean, std, count
    return float((premium_bp - mean) / std), mean, std, count


def _component_detail_for_group(group: pd.DataFrame, basket_value_hint: float | None = None) -> pd.DataFrame:
    records: list[dict[str, Any]] = []
    for _, row in group.iterrows():
        cash_like = bool(row["is_cash_substitute"])
        cash_amount = row["cash_substitute_amount"]
        market_value = row["market_value"]
        price = row["valuation_price"]
        quantity = row["quantity"]

        actual_cash_substitution = cash_like and pd.notna(cash_amount)

        if actual_cash_substitution:
            component_value = float(cash_amount)
            value_source = "cash_substitute_amount"
        elif pd.notna(market_value):
            component_value = float(market_value)
            value_source = "market_value"
        elif pd.notna(price) and pd.notna(quantity):
            component_value = float(quantity) * float(price)
            value_source = "quantity_x_price"
        else:
            component_value = float("nan")
            value_source = "missing"

        cash_substitution_value = 0.0
        if actual_cash_substitution:
            cash_substitution_value = float(cash_amount)

        records.append({
            "trade_date": row["trade_date"],
            "fund_code": row["fund_code"],
            "component_code": row["component_code"],
            "component_name": row["component_name"],
            "quantity": float(quantity) if pd.notna(quantity) else float("nan"),
            "valuation_price": float(price) if pd.notna(price) else float("nan"),
            "component_value": component_value,
            "value_source": value_source,
            "is_suspended": bool(row["is_suspended"]),
            "is_cash_substitute": cash_like,
            "actual_cash_substitution": actual_cash_substitution,
            "cash_substitution_value": cash_substitution_value,
            "component_amount": float(row["component_amount"]) if pd.notna(row["component_amount"]) else float("nan"),
            "input_weight": float(row["weight"]) if pd.notna(row["weight"]) else float("nan"),
        })
    detail = pd.DataFrame.from_records(records)
    if detail.empty:
        return detail
    basket_value = basket_value_hint
    if basket_value is None or not basket_value or pd.isna(basket_value):
        basket_value = float(detail["component_value"].dropna().sum())
    if basket_value and not pd.isna(basket_value):
        detail["computed_weight"] = detail["component_value"].fillna(0) / basket_value
    else:
        detail["computed_weight"] = float("nan")
    detail["component_weight"] = detail["input_weight"].where(detail["input_weight"].notna(), detail["computed_weight"])
    return detail


def _history_stats_for_scan(scan: pd.DataFrame, premium_history: pd.DataFrame | None, config: ScanConfig) -> pd.DataFrame:
    keys = scan[["trade_date", "fund_code", "premium_bp"]].copy()
    keys["premium_zscore"] = float("nan")
    keys["premium_history_mean_bp"] = float("nan")
    keys["premium_history_std_bp"] = float("nan")
    keys["premium_lookback_days"] = 0
    if premium_history is None or premium_history.empty:
        return keys

    hist = premium_history.copy()
    hist["fund_code"] = hist["fund_code"].astype(str)
    hist["trade_date"] = _to_trade_date(hist["trade_date"])
    hist["premium_bp"] = pd.to_numeric(hist["premium_bp"], errors="coerce")
    hist = hist.dropna(subset=["premium_bp"])

    frames: list[pd.DataFrame] = []
    for trade_date, target in keys.groupby("trade_date", sort=False):
        prior = hist[hist["trade_date"] < trade_date].sort_values(["fund_code", "trade_date"])
        prior = prior.groupby("fund_code", group_keys=False).tail(config.lookback_days)
        stats = prior.groupby("fund_code")["premium_bp"].agg(["count", "mean", "std"]).reset_index()
        merged = target[["trade_date", "fund_code", "premium_bp"]].merge(stats, on="fund_code", how="left")
        valid = (merged["count"] >= config.min_history_days) & merged["std"].notna() & (merged["std"] != 0)
        merged["premium_zscore"] = float("nan")
        merged.loc[valid, "premium_zscore"] = (
            (merged.loc[valid, "premium_bp"] - merged.loc[valid, "mean"]) / merged.loc[valid, "std"]
        )
        merged = merged.rename(columns={
            "mean": "premium_history_mean_bp",
            "std": "premium_history_std_bp",
            "count": "premium_lookback_days",
        })
        frames.append(merged[[
            "trade_date",
            "fund_code",
            "premium_zscore",
            "premium_history_mean_bp",
            "premium_history_std_bp",
            "premium_lookback_days",
        ]])
    return pd.concat(frames, ignore_index=True)


def _liquidity_cost_series(
    order_value: pd.Series,
    daily_amount: pd.Series,
    floor_bp: float,
    eta: float,
) -> pd.Series:
    order = pd.to_numeric(order_value, errors="coerce").fillna(0).clip(lower=0)
    amount = pd.to_numeric(daily_amount, errors="coerce")
    cost = pd.Series(0.0, index=order.index)
    active = order > 0
    missing_amount = active & (amount.isna() | (amount <= 0))
    cost.loc[missing_amount] = floor_bp + 50.0
    liquid = active & ~missing_amount
    participation = (order.loc[liquid] / amount.loc[liquid]).clip(lower=0, upper=1)
    cost.loc[liquid] = floor_bp + eta * participation.pow(0.5)
    return cost


def _rank_descending(values: pd.Series) -> pd.Series:
    ranked = values.rank(ascending=False, method="first", na_option="bottom")
    return ranked.fillna(len(values)).astype(int)


def _build_scan_result_vectorized(
    cr: pd.DataFrame,
    constituents: pd.DataFrame,
    daily: pd.DataFrame,
    premium_history: pd.DataFrame | None,
    config: ScanConfig,
    update_time: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    keys = ["trade_date", "fund_code"]
    base = cr.merge(daily, on=keys, how="inner", suffixes=("_cr", "_daily"))
    if base.empty:
        raise ValueError("申赎清单与 ETF 日线没有可匹配的 (trade_date, fund_code)")

    valid_keys = base[keys].drop_duplicates()
    cons = constituents.merge(valid_keys, on=keys, how="inner")
    if cons.empty:
        raise ValueError("没有可匹配的 ETF 成分券数据")

    detail = pd.DataFrame(index=cons.index)
    detail["trade_date"] = cons["trade_date"]
    detail["fund_code"] = cons["fund_code"]
    detail["component_code"] = cons["component_code"]
    detail["component_name"] = cons["component_name"]
    detail["quantity"] = cons["quantity"]
    detail["valuation_price"] = cons["valuation_price"]
    detail["is_suspended"] = cons["is_suspended"].astype(bool)
    detail["is_cash_substitute"] = cons["is_cash_substitute"].astype(bool)
    detail["actual_cash_substitution"] = detail["is_cash_substitute"] & cons["cash_substitute_amount"].notna()
    detail["cash_substitution_value"] = 0.0
    detail.loc[detail["actual_cash_substitution"], "cash_substitution_value"] = cons.loc[
        detail["actual_cash_substitution"], "cash_substitute_amount"
    ].astype(float)

    detail["component_value"] = float("nan")
    detail["value_source"] = "missing"
    cash_mask = detail["actual_cash_substitution"]
    detail.loc[cash_mask, "component_value"] = detail.loc[cash_mask, "cash_substitution_value"]
    detail.loc[cash_mask, "value_source"] = "cash_substitute_amount"

    market_mask = detail["component_value"].isna() & cons["market_value"].notna()
    detail.loc[market_mask, "component_value"] = cons.loc[market_mask, "market_value"].astype(float)
    detail.loc[market_mask, "value_source"] = "market_value"

    price_mask = (
        detail["component_value"].isna()
        & cons["valuation_price"].notna()
        & cons["quantity"].notna()
    )
    detail.loc[price_mask, "component_value"] = (
        cons.loc[price_mask, "quantity"].astype(float) * cons.loc[price_mask, "valuation_price"].astype(float)
    )
    detail.loc[price_mask, "value_source"] = "quantity_x_price"

    group = detail.groupby(keys, sort=False)
    basket_value = group["component_value"].transform("sum")
    detail["computed_weight"] = detail["component_value"].fillna(0) / basket_value.where(basket_value > 0)
    detail["input_weight"] = cons["weight"]
    detail["component_weight"] = detail["input_weight"].where(detail["input_weight"].notna(), detail["computed_weight"])
    weight = detail["component_weight"].fillna(0).clip(lower=0)
    order_value = config.notional * weight
    detail["component_cost_bp"] = _liquidity_cost_series(
        order_value,
        cons["component_amount"],
        config.basket_impact_floor_bp,
        config.impact_eta,
    )
    detail["weighted_component_cost_bp"] = weight * detail["component_cost_bp"]
    detail["missing_price"] = detail["value_source"].eq("missing")

    metrics = detail.groupby(keys, sort=False).agg(
        basket_value=("component_value", "sum"),
        missing_price_count=("missing_price", "sum"),
        cash_substitution_count=("is_cash_substitute", "sum"),
        cash_substitution_amount=("cash_substitution_value", "sum"),
        suspend_count=("is_suspended", "sum"),
        suspend_weight=("component_weight", lambda s: float(s[detail.loc[s.index, "is_suspended"]].fillna(0).sum())),
        basket_leg_cost_bp=("weighted_component_cost_bp", "sum"),
    ).reset_index()

    scan = base.merge(metrics, on=keys, how="inner")
    scan["fund_name"] = scan["fund_name_daily"].where(scan["fund_name_daily"].astype(str) != "", scan["fund_name_cr"])
    scan["exchange"] = scan["exchange_daily"].where(scan["exchange_daily"].astype(str) != "", scan["exchange_cr"])
    scan["cash_component_overlap_amount"] = 0.0
    if config.cash_component_includes_substitutions:
        scan["cash_component_overlap_amount"] = scan["cash_substitution_amount"].where(
            scan["cash_substitution_amount"] > 0,
            0.0,
        )
    scan["adjusted_cash_component"] = scan["cash_component"] - scan["cash_component_overlap_amount"]
    scan["cash_component_overlap_risk"] = (
        (scan["cash_substitution_amount"] > 0)
        & (scan["cash_component"].abs() > 1e-9)
        & (scan["cash_component_overlap_amount"] == 0)
    )
    scan["cash_component_overlap_blocked"] = (
        scan["cash_component_overlap_risk"]
        & config.block_unconfirmed_cash_component_overlap
    )

    scan["self_calc_possible"] = (
        (scan["missing_price_count"] == 0)
        & (scan["basket_value"] > 0)
        & (scan["creation_unit"] > 0)
    )
    scan["iopv"] = float("nan")
    scan["iopv_source"] = "unavailable"
    self_mask = scan["self_calc_possible"]
    scan.loc[self_mask, "iopv"] = (
        (scan.loc[self_mask, "basket_value"] + scan.loc[self_mask, "adjusted_cash_component"])
        / scan.loc[self_mask, "creation_unit"]
    )
    scan.loc[self_mask, "iopv_source"] = "self_calculated_basket"

    direct_mask = (~self_mask) & (scan["iopv_direct"] > 0)
    scan.loc[direct_mask, "iopv"] = scan.loc[direct_mask, "iopv_direct"]
    scan.loc[direct_mask, "iopv_source"] = "cr_unit_nav"

    value_mask = (~self_mask) & (~direct_mask) & (scan["creation_unit_value"] > 0) & (scan["creation_unit"] > 0)
    scan.loc[value_mask, "iopv"] = scan.loc[value_mask, "creation_unit_value"] / scan.loc[value_mask, "creation_unit"]
    scan.loc[value_mask, "iopv_source"] = "cr_creation_unit_value"
    scan["cr_implied_iopv"] = float("nan")
    cr_reference_mask = (scan["creation_unit_value"] > 0) & (scan["creation_unit"] > 0)
    scan.loc[cr_reference_mask, "cr_implied_iopv"] = (
        scan.loc[cr_reference_mask, "creation_unit_value"]
        / scan.loc[cr_reference_mask, "creation_unit"]
    )
    scan["iopv_rel_diff"] = float("nan")
    iopv_compare_mask = (
        scan["self_calc_possible"]
        & scan["cr_implied_iopv"].notna()
        & (scan["cr_implied_iopv"] > 0)
        & scan["iopv"].notna()
        & (scan["iopv"] > 0)
    )
    scan.loc[iopv_compare_mask, "iopv_rel_diff"] = (
        scan.loc[iopv_compare_mask, "iopv"] / scan.loc[iopv_compare_mask, "cr_implied_iopv"] - 1
    ).abs()
    scan["iopv_reconciliation_status"] = "no_reference"
    scan.loc[~scan["self_calc_possible"], "iopv_reconciliation_status"] = "not_self_calculated"
    scan.loc[
        iopv_compare_mask & (scan["iopv_rel_diff"] <= config.iopv_reconciliation_threshold),
        "iopv_reconciliation_status",
    ] = "pass"
    scan.loc[
        iopv_compare_mask & (scan["iopv_rel_diff"] > config.iopv_reconciliation_threshold),
        "iopv_reconciliation_status",
    ] = "failed"

    denominator = scan["basket_value"].where(scan["self_calc_possible"], scan["creation_unit_value"])
    denominator = denominator.where((denominator.notna()) & (denominator > 0), scan["iopv"] * scan["creation_unit"])
    scan["cash_substitution_ratio"] = scan["cash_substitution_amount"] / denominator

    scan["premium_pct"] = scan["etf_close"] / scan["iopv"] - 1
    scan["premium_bp"] = scan["premium_pct"] * 10_000
    stats = _history_stats_for_scan(scan[["trade_date", "fund_code", "premium_bp"]], premium_history, config)
    scan = scan.merge(stats, on=["trade_date", "fund_code"], how="left")
    scan["premium_history_source"] = config.premium_history_source if premium_history is not None else "none"

    scan["is_cross_border"] = [
        _is_cross_border(str(code), str(name), config)
        for code, name in zip(scan["fund_code"], scan["fund_name"])
    ]
    scan["z_threshold_used"] = scan["is_cross_border"].map(
        {True: config.cross_border_z_threshold, False: config.z_threshold}
    )
    scan["raw_edge_bp"] = scan["premium_bp"].abs()
    scan["settlement_days"] = config.settlement_days
    scan["settlement_cost_bp"] = config.settlement_days * config.funding_rate_bp_per_day
    scan["direction"] = "hold"
    scan.loc[scan["premium_bp"] > 0, "direction"] = "create_sell_etf"
    scan.loc[scan["premium_bp"] < 0, "direction"] = "buy_etf_redeem"
    scan["direction_allowed"] = True
    scan.loc[scan["direction"].eq("create_sell_etf"), "direction_allowed"] = scan.loc[
        scan["direction"].eq("create_sell_etf"), "creation_allowed"
    ]
    scan.loc[scan["direction"].eq("buy_etf_redeem"), "direction_allowed"] = scan.loc[
        scan["direction"].eq("buy_etf_redeem"), "redemption_allowed"
    ]
    scan["quota_status"] = scan["direction_allowed"].map({True: "allowed", False: "blocked"})
    scan["quota_penalty_bp"] = scan["direction_allowed"].map({True: 0.0, False: config.quota_penalty_bp})
    scan["tax_fee_bp"] = 0.0
    scan.loc[scan["direction"].eq("create_sell_etf"), "tax_fee_bp"] = config.tax_fee_bp_premium
    scan.loc[scan["direction"].eq("buy_etf_redeem"), "tax_fee_bp"] = config.tax_fee_bp_discount

    scan["etf_leg_cost_bp"] = _liquidity_cost_series(
        pd.Series(config.notional, index=scan.index),
        scan["etf_amount"],
        config.etf_impact_floor_bp,
        config.impact_eta,
    )
    scan["cash_substitution_cost_bp"] = scan["cash_substitution_ratio"] * config.cash_substitution_penalty_bp_per_100pct
    scan["fx_cost_bp"] = scan["is_cross_border"].map({True: config.cross_border_fx_cost_bp, False: 0.0})
    scan["impact_cost_bp"] = (
        scan["etf_leg_cost_bp"]
        + scan["basket_leg_cost_bp"]
        + scan["cash_substitution_cost_bp"]
        + scan["fx_cost_bp"]
    )
    scan["net_edge_bp"] = (
        scan["raw_edge_bp"]
        - scan["settlement_cost_bp"]
        - scan["quota_penalty_bp"]
        - scan["tax_fee_bp"]
        - scan["impact_cost_bp"]
    )

    def _reasons(row: pd.Series) -> str:
        reasons: list[str] = []
        if pd.isna(row["iopv"]) or row["iopv"] <= 0:
            reasons.append("invalid_iopv")
        if row["missing_price_count"]:
            reasons.append("missing_component_price")
        if not row["self_calc_possible"]:
            reasons.append("iopv_not_self_calculated")
        if row["iopv_reconciliation_status"] == "failed":
            reasons.append("iopv_reconciliation_failed")
        if row["cash_component_overlap_blocked"]:
            reasons.append("cash_component_overlap_unconfirmed")
        if pd.isna(row["premium_zscore"]):
            reasons.append("insufficient_premium_history")
        elif abs(row["premium_zscore"]) < row["z_threshold_used"]:
            reasons.append("zscore_below_threshold")
        if row["cash_substitution_ratio"] > config.cash_substitution_exclude_ratio:
            reasons.append("cash_substitution_ratio_gt_5pct")
        if row["direction"] == "hold":
            reasons.append("no_premium_direction")
        if not row["direction_allowed"]:
            reasons.append("creation_or_redemption_disabled")
        if pd.isna(row["net_edge_bp"]) or row["net_edge_bp"] <= config.min_net_edge_bp:
            reasons.append("net_edge_non_positive")
        return ";".join(reasons)

    scan["block_reason"] = scan.apply(_reasons, axis=1)
    hard_tokens = (
        "invalid_iopv",
        "missing_component_price",
        "iopv_not_self_calculated",
        "iopv_reconciliation_failed",
        "cash_component_overlap_unconfirmed",
        "cash_substitution_ratio_gt_5pct",
        "creation_or_redemption_disabled",
    )
    scan["arbitrage_gate_pass"] = scan["block_reason"].eq("")
    scan["signal"] = "watch"
    scan.loc[scan["arbitrage_gate_pass"], "signal"] = "arbitrage"
    hard_mask = scan["block_reason"].map(lambda s: any(token in s for token in hard_tokens))
    scan.loc[hard_mask, "signal"] = "blocked"
    scan["cash_substitution_excluded"] = scan["cash_substitution_ratio"] > config.cash_substitution_exclude_ratio
    scan["tradable"] = (
        scan["direction_allowed"]
        & scan["missing_price_count"].eq(0)
        & scan["self_calc_possible"]
        & scan["iopv_reconciliation_status"].ne("failed")
        & ~scan["cash_component_overlap_blocked"]
        & (scan["cash_substitution_ratio"] <= config.cash_substitution_exclude_ratio)
        & (scan["iopv"] > 0)
    )
    scan["risk_level"] = "low"
    scan.loc[scan["is_cross_border"] | (scan["suspend_count"] > 0) | (scan["cash_substitution_ratio"] > 0), "risk_level"] = "medium"
    scan.loc[scan["signal"].eq("blocked"), "risk_level"] = "high"
    scan["timezone_gap_flag"] = scan["is_cross_border"]
    scan["premium_persistence_score"] = float("nan")
    scan["data_quality_score"] = (
        100
        - (scan["missing_price_count"].clip(upper=2) * 30)
        - (scan["iopv_reconciliation_status"].eq("failed").astype(int) * 30)
        - (scan["cash_component_overlap_blocked"].astype(int) * 20)
        - (scan["cash_substitution_ratio"].fillna(0).clip(upper=0.2) * 100)
        - (scan["suspend_weight"].fillna(0).clip(upper=1.0) * 20)
    ).clip(lower=0).round(2)
    scan["asset_type"] = "fund_etf"
    scan["data_version"] = "etf-premium-v1"
    scan["update_time"] = update_time

    detail = detail.merge(scan[keys + ["fund_name", "cash_substitution_ratio"]], on=keys, how="left")
    detail["data_version"] = "etf-premium-v1"
    detail["update_time"] = update_time

    output_columns = [
        "trade_date", "asset_type", "fund_code", "fund_name", "exchange", "etf_close",
        "creation_unit", "creation_unit_value", "basket_value", "cash_component",
        "adjusted_cash_component", "cash_component_overlap_amount",
        "cash_component_overlap_risk", "cash_component_overlap_blocked",
        "iopv", "iopv_source", "self_calc_possible", "cr_implied_iopv",
        "iopv_rel_diff", "iopv_reconciliation_status",
        "premium_pct", "premium_bp", "premium_zscore",
        "premium_lookback_days", "premium_history_source",
        "premium_history_mean_bp", "premium_history_std_bp",
        "z_threshold_used", "raw_edge_bp", "settlement_days", "settlement_cost_bp",
        "quota_status", "quota_penalty_bp", "tax_fee_bp", "etf_leg_cost_bp",
        "basket_leg_cost_bp", "cash_substitution_cost_bp", "fx_cost_bp", "impact_cost_bp",
        "net_edge_bp", "cash_substitution_count", "cash_substitution_amount",
        "cash_substitution_ratio", "cash_substitution_excluded", "suspend_count",
        "suspend_weight", "missing_price_count", "is_cross_border", "timezone_gap_flag",
        "premium_persistence_score", "creation_allowed", "redemption_allowed", "tradable",
        "direction", "arbitrage_gate_pass", "signal", "risk_level", "block_reason",
        "data_quality_score", "data_version", "update_time",
    ]
    scan = scan[output_columns].sort_values(["trade_date", "net_edge_bp"], ascending=[True, False]).reset_index(drop=True)
    scan["net_edge_rank"] = scan.groupby("trade_date")["net_edge_bp"].transform(_rank_descending)
    scan["premium_rank"] = scan.groupby("trade_date")["premium_bp"].transform(_rank_descending)
    scan["abs_premium_rank"] = scan.groupby("trade_date")["premium_bp"].transform(lambda s: _rank_descending(s.abs()))
    return scan, detail.reset_index(drop=True)


def build_scan_result(
    cr_data: Any,
    constituents_data: Any,
    fund_daily_data: Any,
    premium_history: pd.DataFrame | None = None,
    config: ScanConfig | None = None,
    update_time: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    config = config or ScanConfig()
    update_time = update_time or datetime.now().isoformat(timespec="seconds")
    cr = normalize_cr(cr_data)
    constituents = normalize_constituents(constituents_data)
    daily = normalize_fund_daily(fund_daily_data)
    return _build_scan_result_vectorized(cr, constituents, daily, premium_history, config, update_time)


def _get_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"请先设置环境变量 {name}")
    return value


def _symbols_arg(symbol: str | None) -> list[str] | None:
    if not symbol:
        return None
    return [s.strip() for s in symbol.split(",") if s.strip()]


def _chunks(values: list[str], size: int = 800):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def enrich_a_share_constituent_prices(
    panda_data,
    trade_date: str,
    constituents: pd.DataFrame,
) -> pd.DataFrame:
    """Add A-share constituent close/amount/trade_status to the raw constituent table.

    ETF constituent APIs provide PCF quantities and cash-substitution fields, but
    not valuation prices. A-share equity constituents can be valued from
    get_stock_daily. Other assets remain unpriced and will be blocked by
    iopv_not_self_calculated.
    """
    df = constituents.copy()
    if df.empty:
        return df
    comp_col = _find_col(df, "component_code", required=False)
    if comp_col is None:
        return df

    symbols = (
        df[comp_col]
        .astype(str)
        .str.strip()
        .dropna()
        .unique()
        .tolist()
    )
    a_share_symbols = sorted({
        s for s in symbols
        if s.endswith(".SH") or s.endswith(".SZ") or s.endswith(".BJ")
    })
    if not a_share_symbols:
        return df

    date_compact = trade_date.replace("-", "")
    frames: list[pd.DataFrame] = []
    for chunk in _chunks(a_share_symbols):
        price = panda_data.get_stock_daily(
            start_date=date_compact,
            end_date=date_compact,
            symbol=chunk,
            fields=["close", "amount", "trade_status"],
        )
        if price is not None and not price.empty:
            frames.append(price)
    if not frames:
        return df

    prices = pd.concat(frames, ignore_index=True)
    prices = prices.rename(columns={
        "symbol": comp_col,
        "close": "valuation_price",
        "amount": "component_amount",
        "trade_status": "trade_status",
    })[[comp_col, "valuation_price", "component_amount", "trade_status"]]
    prices = prices.drop_duplicates(subset=[comp_col], keep="last")
    return df.merge(prices, on=comp_col, how="left")


def load_etf_scan_data(
    trade_date: str,
    symbols: list[str] | None = None,
    exchange: str | None = None,
    enrich_prices: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    import panda_data

    username = _get_env("PANDA_DATA_USERNAME")
    password = _get_env("PANDA_DATA_PASSWORD")
    panda_data.init_token(username=username, password=password)

    date_compact = trade_date.replace("-", "")
    cr = panda_data.get_fund_etf_cr(
        start_date=date_compact,
        end_date=date_compact,
        symbol=symbols,
        exchange=exchange,
    )
    constituents = panda_data.get_fund_etf_constituents(
        start_date=date_compact,
        end_date=date_compact,
        symbol=symbols,
        exchange=exchange,
    )
    if enrich_prices:
        constituents = enrich_a_share_constituent_prices(panda_data, date_compact, constituents)
    daily = panda_data.get_fund_daily(
        start_date=date_compact,
        end_date=date_compact,
        symbol=symbols,
        exchange=exchange,
    )
    return cr, constituents, daily


def main() -> None:
    parser = argparse.ArgumentParser(description="ETF 折溢价横截面扫描")
    parser.add_argument("--date", required=True, help="交易日期，YYYYMMDD 或 YYYY-MM-DD")
    parser.add_argument("--symbol", default=None, help="ETF 代码，多个用英文逗号分隔")
    parser.add_argument("--exchange", default=None, help="交易所，可选")
    parser.add_argument("--history-parquet", default=None, help="历史扫描结果 parquet，用于 z-score")
    parser.add_argument("--output-dir", default=None, help="输出目录；不传则只打印主结果")
    args = parser.parse_args()

    premium_history = pd.read_parquet(args.history_parquet) if args.history_parquet else None
    cr, constituents, daily = load_etf_scan_data(args.date, _symbols_arg(args.symbol), args.exchange)
    scan, detail = build_scan_result(cr, constituents, daily, premium_history=premium_history)

    if args.output_dir:
        output_dir = Path(args.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        scan.to_parquet(output_dir / "etf_premium_scan.parquet", index=False)
        detail.to_parquet(output_dir / "etf_constituent_risk.parquet", index=False)

    display_cols = [
        "trade_date", "fund_code", "fund_name", "premium_bp", "premium_zscore",
        "cash_substitution_ratio", "impact_cost_bp", "net_edge_bp", "direction",
        "signal", "block_reason",
    ]
    print(scan[display_cols].to_string(index=False))


if __name__ == "__main__":
    main()
