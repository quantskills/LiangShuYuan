from __future__ import annotations

import argparse
import json
import math
import os
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional in validation environments.
    def load_dotenv(*_args, **_kwargs):
        return False


BUILD_ID = "lynch-peg-hunter"
BUILD_NAME = "Peter Lynch PEG Growth Stock Hunter"


def _load_env_from_parents() -> None:
    here = Path(__file__).resolve()
    for parent in (here.parent, *here.parents):
        env_path = parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
            return


_load_env_from_parents()


@dataclass(frozen=True)
class LynchPegConfig:
    as_of_date: str | None = None
    market: str = "cn"
    exchange: str = "SH"
    load_from_panda: bool = False
    chunk_size: int = 800
    max_universe: int | None = None
    start_quarter: str = "2023q1"
    end_quarter: str | None = None
    min_growth_pct: float = 15.0
    max_growth_pct: float = 50.0
    preferred_growth_ceiling_pct: float = 30.0
    buy_peg_max: float = 1.0
    watch_peg_max: float = 1.5
    max_pe: float = 45.0
    min_recommendations: int = 3
    min_buy_ratio: float = 0.50
    min_ocf_to_profit: float = 0.80
    buy_score_min: float = 70.0
    watch_score_min: float = 50.0
    max_position_pct: float = 0.10
    data_version: str = "lynch-peg-v1"


DEFAULT_RECOMMENDATION_FIELDS = [
    "symbol",
    "strong_buy_num",
    "buy_num",
    "hold",
    "sell_num",
    "strong_sell_num",
    "no_opinion_num",
    "recommendations_num",
    "mean",
    "median",
]

DEFAULT_MKTFIN_FIELDS = [
    "symbol",
    "date",
    "period_end_date",
    "curr_peg",
    "curr_peg_ttm",
    "curr_peg_issue",
    "curr_peg_issue_ttm",
    "curr_pe_dil_excl_ttm",
    "curr_pe_basic_excl_ttm",
    "curr_pe_dil_incl_ttm",
    "curr_pe_basic_incl_ttm",
    "curr_pb",
    "curr_pb_issue",
    "curr_cash_to_mcap_ratio",
    "curr_price_to_fcf_pershr_ttm",
    "curr_price_to_ocf_pershr_ttm",
    "curr_ev_to_rev_ttm",
]

DEFAULT_FINA_REPORT_FIELDS = [
    "symbol",
    "date",
    "quarter",
    "period_end_date",
    "end_date",
    "operating_revenue",
    "np_parent_owners",
    "net_profit_cut",
    "net_operate_cashflow",
    "basic_eps",
    "eps_cut_epscut",
    "operating_revenue_yoy",
    "np_parent_minority_pany_yoy",
    "ne_t_minority_ty_yoy",
    "net_operate_cash_flow_yoy",
    "basic_eps_yoy",
    "eps_cut_yoy",
]

A_SHARE_REPORT_FIELDS = [
    "symbol",
    "date",
    "quarter",
    "if_adjusted",
    "is_revenue",
    "is_n_income_attr_p",
    "is_net_after_nr",
    "cfs_net_cash_operating",
    "is_basic_eps",
    "bs_total_hldr_eqy_exc_min_int",
    "bs_money_cap",
]


FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "symbol": ("symbol", "stock_code", "ts_code", "code", "ticker"),
    "date": ("date", "trade_date", "info_date", "report_date", "publish_date"),
    "period_end_date": ("period_end_date", "end_date", "report_period", "fiscal_date"),
    "quarter": ("quarter", "end_quarter", "report_quarter", "fiscal_quarter"),
    "peg": ("curr_peg_ttm", "curr_peg_issue_ttm", "curr_peg", "curr_peg_issue", "peg"),
    "pe": (
        "curr_pe_dil_excl_ttm",
        "curr_pe_basic_excl_ttm",
        "curr_pe_dil_incl_ttm",
        "curr_pe_basic_incl_ttm",
        "curr_pe_dil_excl",
        "curr_pe_basic_excl",
        "pe_ttm",
        "pe",
    ),
    "pb": ("curr_pb", "curr_pb_issue", "pb"),
    "cash_to_mcap": ("curr_cash_to_mcap_ratio", "curr_cash_to_mcap_ratio_lfy", "cash_to_mcap"),
    "price_to_fcf": (
        "curr_price_to_fcf_pershr_ttm",
        "curr_price_to_fcf_pershr_issue_ttm",
        "price_to_fcf",
    ),
    "price_to_ocf": (
        "curr_price_to_ocf_pershr_ttm",
        "curr_price_to_ocf_pershr_issue_ttm",
        "price_to_ocf",
    ),
    "ev_to_rev": ("curr_ev_to_rev_ttm", "curr_ev_to_rev", "ev_to_rev"),
    "strong_buy_num": ("strong_buy_num", "strong_buy", "strong_buy_num_week"),
    "buy_num": ("buy_num", "buy", "buy_num_week"),
    "hold_num": ("hold", "hold_num", "hold_num_week"),
    "sell_num": ("sell_num", "sell", "sell_num_week"),
    "strong_sell_num": ("strong_sell_num", "strong_sell", "strong_sell_num_week"),
    "no_opinion_num": ("no_opinion_num", "no_opinion", "no_opinion_num_week"),
    "recommendations_num": ("recommendations_num", "recommendation_num", "rec_num", "coverage"),
    "target_mean": ("mean", "target_mean", "recommendation_mean"),
    "target_median": ("median", "target_median", "recommendation_median"),
    "operating_revenue": ("operating_revenue", "is_revenue", "revenue", "total_revenue"),
    "net_profit": ("net_profit_cut", "is_net_after_nr", "np_parent_owners", "is_n_income_attr_p", "net_profit", "profit_parent"),
    "net_profit_raw": ("np_parent_owners", "is_n_income_attr_p", "net_profit", "profit_parent"),
    "operating_cashflow": ("net_operate_cashflow", "cfs_net_cash_operating", "operating_cashflow", "ocf"),
    "eps": ("eps_cut_epscut", "basic_eps", "is_basic_eps", "eps"),
    "profit_growth_yoy": (
        "ne_t_minority_ty_yoy",
        "np_parent_minority_pany_yoy",
        "net_profit_yoy",
        "profit_growth_pct",
    ),
    "revenue_growth_yoy": ("operating_revenue_yoy", "revenue_growth_pct"),
    "ocf_growth_yoy": ("net_operate_cash_flow_yoy", "ocf_growth_pct"),
    "eps_growth_yoy": ("eps_cut_yoy", "basic_eps_yoy", "eps_growth_pct"),
}


def _config_from(config: dict[str, Any] | LynchPegConfig | None) -> LynchPegConfig:
    if config is None:
        return LynchPegConfig()
    if isinstance(config, LynchPegConfig):
        return config
    allowed = {field.name for field in fields(LynchPegConfig)}
    unknown = sorted(set(config) - allowed)
    if unknown:
        raise ValueError(f"未知配置字段: {unknown}")
    return LynchPegConfig(**{k: v for k, v in config.items() if k in allowed})


def _as_frame(data: Any, name: str, required: bool = True) -> pd.DataFrame:
    if data is None:
        df = pd.DataFrame()
    elif isinstance(data, pd.DataFrame):
        df = data.copy()
    elif isinstance(data, dict):
        if any(isinstance(v, (list, tuple, pd.Series)) for v in data.values()):
            df = pd.DataFrame(data)
        else:
            df = pd.DataFrame([data])
    else:
        df = pd.DataFrame(data)
    if required and df.empty:
        raise ValueError(f"{name} 不能为空")
    return df


def _find_col(df: pd.DataFrame, logical_name: str, required: bool = True) -> str | None:
    aliases = FIELD_ALIASES[logical_name]
    lower_to_original = {str(col).lower(): col for col in df.columns}
    for alias in aliases:
        if alias.lower() in lower_to_original:
            return lower_to_original[alias.lower()]
    if required:
        raise ValueError(f"缺少字段 {logical_name}，可接受别名: {aliases}")
    return None


def _numeric_from_aliases(df: pd.DataFrame, logical_name: str, default: float = float("nan")) -> pd.Series:
    col = _find_col(df, logical_name, required=False)
    if col is None:
        return pd.Series([default] * len(df), index=df.index, dtype="float64")
    return pd.to_numeric(df[col], errors="coerce")


def _text_from_aliases(df: pd.DataFrame, logical_name: str, default: str = "") -> pd.Series:
    col = _find_col(df, logical_name, required=False)
    if col is None:
        return pd.Series([default] * len(df), index=df.index)
    return df[col].fillna(default).astype(str)


def _normalize_date_value(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "nan", "nat"}:
        return None
    compact = text.replace("-", "").replace("/", "")[:8]
    parsed = pd.to_datetime(compact, format="%Y%m%d", errors="coerce")
    if pd.notna(parsed):
        return parsed.strftime("%Y-%m-%d")
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.notna(parsed):
        return parsed.strftime("%Y-%m-%d")
    return text[:10]


def _normalize_date_series(values: pd.Series) -> pd.Series:
    return values.map(_normalize_date_value)


def _date_sort_series(values: pd.Series) -> pd.Series:
    normalized = _normalize_date_series(values).fillna("")
    compact = normalized.astype(str).str.replace("-", "", regex=False).str.slice(0, 8)
    return pd.to_datetime(compact, format="%Y%m%d", errors="coerce")


def _as_of_filter(df: pd.DataFrame, date_col: str | None, as_of_date: str | None, name: str) -> pd.DataFrame:
    if df.empty or date_col is None or as_of_date is None:
        return df
    as_of = pd.to_datetime(_normalize_date_value(as_of_date), errors="coerce")
    if pd.isna(as_of):
        raise ValueError(f"as_of_date 无法解析: {as_of_date}")
    dates = _date_sort_series(df[date_col])
    filtered = df[(dates.isna()) | (dates <= as_of)].copy()
    if filtered.empty:
        raise ValueError(f"{name} 在 as_of_date={as_of_date} 之前无可用数据")
    return filtered


def _valid_positive(value: Any) -> bool:
    return value is not None and not pd.isna(value) and float(value) > 0 and math.isfinite(float(value))


def _safe_div(numerator: Any, denominator: Any) -> float:
    if numerator is None or denominator is None or pd.isna(numerator) or pd.isna(denominator):
        return float("nan")
    denominator = float(denominator)
    if denominator == 0 or not math.isfinite(denominator):
        return float("nan")
    return float(numerator) / denominator


def _safe_growth_pct(current: Any, base: Any) -> float:
    if not _valid_positive(current) or not _valid_positive(base):
        return float("nan")
    return (float(current) / float(base) - 1.0) * 100.0


def _quarter_to_index(value: Any, period_end_date: Any = None) -> int | None:
    if value is not None and not pd.isna(value):
        text = str(value).strip().lower()
        if "q" in text:
            parts = text.replace(" ", "").split("q", 1)
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                quarter = int(parts[1])
                if 1 <= quarter <= 4:
                    return int(parts[0]) * 4 + quarter
    normalized = _normalize_date_value(period_end_date)
    if not normalized:
        return None
    parsed = pd.to_datetime(normalized, errors="coerce")
    if pd.isna(parsed):
        return None
    quarter = (int(parsed.month) - 1) // 3 + 1
    return int(parsed.year) * 4 + quarter


def _index_to_quarter(index: int | None) -> str:
    if index is None:
        return ""
    year = (index - 1) // 4
    quarter = index - year * 4
    return f"{year}q{quarter}"


def normalize_market_finance(data: Any, as_of_date: str | None = None) -> pd.DataFrame:
    df = _as_frame(data, "市场财务指标", required=True)
    symbol_col = _find_col(df, "symbol")
    date_col = _find_col(df, "date", required=False)
    period_col = _find_col(df, "period_end_date", required=False)
    df = _as_of_filter(df, date_col, as_of_date, "市场财务指标")

    out = pd.DataFrame(index=df.index)
    out["symbol"] = df[symbol_col].astype(str).str.strip()
    out["market_finance_date"] = _normalize_date_series(df[date_col]) if date_col else ""
    out["period_end_date"] = _normalize_date_series(df[period_col]) if period_col else ""
    out["peg_raw"] = _numeric_from_aliases(df, "peg")
    out["pe_ttm"] = _numeric_from_aliases(df, "pe")
    out["pb"] = _numeric_from_aliases(df, "pb")
    out["cash_to_mcap"] = _numeric_from_aliases(df, "cash_to_mcap")
    out["price_to_fcf"] = _numeric_from_aliases(df, "price_to_fcf")
    out["price_to_ocf"] = _numeric_from_aliases(df, "price_to_ocf")
    out["ev_to_rev"] = _numeric_from_aliases(df, "ev_to_rev")
    out["_date_sort"] = _date_sort_series(df[date_col]) if date_col else pd.NaT
    out["_period_sort"] = _date_sort_series(df[period_col]) if period_col else pd.NaT
    out = out[out["symbol"].ne("")]
    if out.empty:
        raise ValueError("市场财务指标缺少有效 symbol")
    out = out.sort_values(["symbol", "_date_sort", "_period_sort"], na_position="first")
    out = out.drop_duplicates("symbol", keep="last")
    return out.drop(columns=["_date_sort", "_period_sort"]).reset_index(drop=True)


def normalize_recommendation(data: Any) -> pd.DataFrame:
    df = _as_frame(data, "买卖建议一致预期", required=True)
    symbol_col = _find_col(df, "symbol")
    out = pd.DataFrame(index=df.index)
    out["symbol"] = df[symbol_col].astype(str).str.strip()

    for col in [
        "strong_buy_num",
        "buy_num",
        "hold_num",
        "sell_num",
        "strong_sell_num",
        "no_opinion_num",
        "recommendations_num",
        "target_mean",
        "target_median",
    ]:
        out[col] = _numeric_from_aliases(df, col).fillna(0.0)

    counted_total = (
        out["strong_buy_num"]
        + out["buy_num"]
        + out["hold_num"]
        + out["sell_num"]
        + out["strong_sell_num"]
        + out["no_opinion_num"]
    )
    out["recommendations_num"] = out["recommendations_num"].where(out["recommendations_num"] > 0, counted_total)
    rec_denominator = out["recommendations_num"].where(out["recommendations_num"] > 0)
    out["buy_ratio"] = (out["strong_buy_num"] + out["buy_num"]) / rec_denominator
    out["sell_ratio"] = (out["sell_num"] + out["strong_sell_num"]) / rec_denominator
    out["analyst_score"] = (
        (2 * out["strong_buy_num"] + out["buy_num"] - out["sell_num"] - 2 * out["strong_sell_num"])
        / (2 * rec_denominator)
    ).clip(lower=-1.0, upper=1.0)
    out = out[out["symbol"].ne("")]
    if out.empty:
        raise ValueError("买卖建议一致预期缺少有效 symbol")
    return out.drop_duplicates("symbol", keep="last").reset_index(drop=True)


def normalize_fina_reports(data: Any, as_of_date: str | None = None) -> pd.DataFrame:
    df = _as_frame(data, "财务季度报告", required=True)
    symbol_col = _find_col(df, "symbol")
    date_col = _find_col(df, "date", required=False)
    period_col = _find_col(df, "period_end_date", required=False)
    quarter_col = _find_col(df, "quarter", required=False)
    df = _as_of_filter(df, date_col, as_of_date, "财务季度报告")

    norm = pd.DataFrame(index=df.index)
    norm["symbol"] = df[symbol_col].astype(str).str.strip()
    norm["report_date"] = _normalize_date_series(df[date_col]) if date_col else ""
    norm["period_end_date"] = _normalize_date_series(df[period_col]) if period_col else ""
    norm["quarter"] = _text_from_aliases(df, "quarter", default="") if quarter_col else ""
    norm["operating_revenue"] = _numeric_from_aliases(df, "operating_revenue")
    norm["net_profit"] = _numeric_from_aliases(df, "net_profit")
    norm["net_profit_raw"] = _numeric_from_aliases(df, "net_profit_raw")
    norm["operating_cashflow"] = _numeric_from_aliases(df, "operating_cashflow")
    norm["eps"] = _numeric_from_aliases(df, "eps")
    norm["direct_profit_growth_pct"] = _numeric_from_aliases(df, "profit_growth_yoy")
    norm["direct_revenue_growth_pct"] = _numeric_from_aliases(df, "revenue_growth_yoy")
    norm["direct_ocf_growth_pct"] = _numeric_from_aliases(df, "ocf_growth_yoy")
    norm["direct_eps_growth_pct"] = _numeric_from_aliases(df, "eps_growth_yoy")
    norm["quarter_index"] = [
        _quarter_to_index(quarter, period_end)
        for quarter, period_end in zip(norm["quarter"], norm["period_end_date"])
    ]
    norm["_report_sort"] = _date_sort_series(norm["report_date"])
    norm = norm[norm["symbol"].ne("")]
    if norm.empty:
        raise ValueError("财务季度报告缺少有效 symbol")

    rows: list[dict[str, Any]] = []
    for symbol, group in norm.sort_values(["quarter_index", "_report_sort"], na_position="first").groupby("symbol", sort=False):
        latest = group.drop_duplicates("quarter_index", keep="last").tail(1).iloc[0]
        quarter_index = latest["quarter_index"]
        prev = pd.DataFrame()
        if quarter_index is not None and not pd.isna(quarter_index):
            prev = group[group["quarter_index"] == int(quarter_index) - 4].drop_duplicates("quarter_index", keep="last")
        prev_row = prev.iloc[-1] if not prev.empty else None

        calc_profit_growth = _safe_growth_pct(
            latest["net_profit"],
            prev_row["net_profit"] if prev_row is not None else float("nan"),
        )
        calc_revenue_growth = _safe_growth_pct(
            latest["operating_revenue"],
            prev_row["operating_revenue"] if prev_row is not None else float("nan"),
        )
        calc_eps_growth = _safe_growth_pct(
            latest["eps"],
            prev_row["eps"] if prev_row is not None else float("nan"),
        )

        profit_growth = latest["direct_profit_growth_pct"]
        growth_source = "report_direct_profit_yoy"
        if pd.isna(profit_growth):
            profit_growth = calc_profit_growth
            growth_source = "same_quarter_profit_growth"
        if pd.isna(profit_growth):
            profit_growth = latest["direct_eps_growth_pct"]
            growth_source = "report_direct_eps_yoy"
        if pd.isna(profit_growth):
            profit_growth = calc_eps_growth
            growth_source = "same_quarter_eps_growth"
        if pd.isna(profit_growth):
            profit_growth = latest["direct_revenue_growth_pct"]
            growth_source = "report_direct_revenue_yoy"
        if pd.isna(profit_growth):
            profit_growth = calc_revenue_growth
            growth_source = "same_quarter_revenue_growth"

        revenue_growth = latest["direct_revenue_growth_pct"]
        if pd.isna(revenue_growth):
            revenue_growth = calc_revenue_growth
        eps_growth = latest["direct_eps_growth_pct"]
        if pd.isna(eps_growth):
            eps_growth = calc_eps_growth
        ocf_to_profit = _safe_div(latest["operating_cashflow"], abs(float(latest["net_profit"])) if pd.notna(latest["net_profit"]) else float("nan"))

        rows.append({
            "symbol": symbol,
            "latest_quarter": _index_to_quarter(int(quarter_index)) if quarter_index is not None and not pd.isna(quarter_index) else str(latest["quarter"]),
            "financial_report_date": latest["report_date"],
            "latest_net_profit": latest["net_profit"],
            "latest_net_profit_raw": latest["net_profit_raw"],
            "latest_operating_revenue": latest["operating_revenue"],
            "latest_operating_cashflow": latest["operating_cashflow"],
            "latest_eps": latest["eps"],
            "profit_growth_pct": profit_growth,
            "revenue_growth_pct": revenue_growth,
            "eps_growth_pct": eps_growth,
            "ocf_growth_pct": latest["direct_ocf_growth_pct"],
            "ocf_to_net_profit": ocf_to_profit,
            "growth_source": growth_source,
        })

    return pd.DataFrame(rows)


def _score_peg(peg: float) -> float:
    if not _valid_positive(peg):
        return 0.0
    peg = float(peg)
    if peg <= 0.5:
        return 35.0
    if peg <= 0.75:
        return 32.0
    if peg <= 1.0:
        return 28.0
    if peg <= 1.5:
        return 15.0
    if peg <= 2.0:
        return 6.0
    return 0.0


def _score_growth(growth_pct: float, config: LynchPegConfig) -> float:
    if not _valid_positive(growth_pct):
        return 0.0
    growth_pct = float(growth_pct)
    if config.min_growth_pct <= growth_pct <= config.preferred_growth_ceiling_pct:
        return 25.0
    if config.preferred_growth_ceiling_pct < growth_pct <= config.max_growth_pct:
        return 18.0
    if 0 < growth_pct < config.min_growth_pct:
        return max(0.0, 10.0 * growth_pct / config.min_growth_pct)
    return 8.0


def _score_valuation(pe_ttm: float, config: LynchPegConfig) -> float:
    if not _valid_positive(pe_ttm):
        return 0.0
    pe_ttm = float(pe_ttm)
    if pe_ttm <= 25:
        return 10.0
    if pe_ttm <= config.max_pe:
        return 6.0
    if pe_ttm <= config.max_pe * 1.5:
        return 2.0
    return 0.0


def _score_quality(row: pd.Series, config: LynchPegConfig) -> float:
    score = 0.0
    if _valid_positive(row.get("latest_net_profit")):
        score += 5.0
    ocf_to_profit = row.get("ocf_to_net_profit")
    if pd.notna(ocf_to_profit) and ocf_to_profit >= config.min_ocf_to_profit:
        score += 8.0
    elif pd.notna(ocf_to_profit) and ocf_to_profit > 0:
        score += 3.0
    revenue_growth = row.get("revenue_growth_pct")
    if pd.notna(revenue_growth) and revenue_growth >= config.min_growth_pct:
        score += 4.0
    elif pd.notna(revenue_growth) and revenue_growth > 0:
        score += 2.0
    cash_to_mcap = row.get("cash_to_mcap")
    if pd.notna(cash_to_mcap) and cash_to_mcap >= 0.05:
        score += 3.0
    price_to_fcf = row.get("price_to_fcf")
    if pd.notna(price_to_fcf) and 0 < price_to_fcf <= 50:
        score += 3.0
    return min(score, 20.0)


def _score_consensus(row: pd.Series) -> float:
    rec_num = row.get("recommendations_num")
    buy_ratio = row.get("buy_ratio")
    analyst_score = row.get("analyst_score")
    if not _valid_positive(rec_num) or pd.isna(buy_ratio):
        return 0.0
    normalized_analyst = 0.0 if pd.isna(analyst_score) else max(0.0, (float(analyst_score) + 1.0) / 2.0)
    return min(10.0, float(buy_ratio) * 5.0 + normalized_analyst * 5.0)


def _evaluate_row(row: pd.Series, config: LynchPegConfig, trade_date: str, update_time: str) -> dict[str, Any]:
    pe_ttm = row.get("pe_ttm")
    growth_pct = row.get("profit_growth_pct")
    peg_raw = row.get("peg_raw")
    if _valid_positive(peg_raw):
        peg = float(peg_raw)
        peg_source = "panda_curr_peg"
    elif _valid_positive(pe_ttm) and _valid_positive(growth_pct):
        peg = float(pe_ttm) / float(growth_pct)
        peg_source = "pe_div_profit_growth"
    else:
        peg = float("nan")
        peg_source = "unavailable"

    peg_score = _score_peg(peg)
    growth_score = _score_growth(growth_pct, config)
    valuation_score = _score_valuation(pe_ttm, config)
    quality_score = _score_quality(row, config)
    consensus_score = _score_consensus(row)
    lynch_score = round(peg_score + growth_score + valuation_score + quality_score + consensus_score, 2)

    reasons: list[str] = []
    hard_reasons: list[str] = []
    if pd.isna(row.get("pe_ttm")):
        hard_reasons.append("missing_pe")
    elif not _valid_positive(row.get("pe_ttm")):
        hard_reasons.append("non_positive_pe")
    if pd.isna(growth_pct):
        hard_reasons.append("missing_growth")
    elif not _valid_positive(growth_pct):
        hard_reasons.append("non_positive_growth")
    if pd.isna(peg):
        hard_reasons.append("missing_peg")
    if _valid_positive(peg) and peg > config.watch_peg_max:
        hard_reasons.append("peg_above_watch_threshold")
    if _valid_positive(pe_ttm) and pe_ttm > config.max_pe:
        reasons.append("pe_above_max")
    if _valid_positive(growth_pct) and growth_pct < config.min_growth_pct:
        reasons.append("growth_below_lynch_floor")
    if _valid_positive(growth_pct) and growth_pct > config.max_growth_pct:
        reasons.append("growth_too_fast_verify_sustainability")
    if pd.isna(row.get("latest_net_profit")):
        reasons.append("missing_net_profit")
    elif not _valid_positive(row.get("latest_net_profit")):
        hard_reasons.append("non_positive_net_profit")
    if pd.notna(row.get("ocf_to_net_profit")) and row.get("ocf_to_net_profit") < config.min_ocf_to_profit:
        reasons.append("weak_cashflow_conversion")
    if not _valid_positive(row.get("recommendations_num")) or row.get("recommendations_num") < config.min_recommendations:
        reasons.append("insufficient_analyst_coverage")
    if pd.isna(row.get("buy_ratio")) or row.get("buy_ratio") < config.min_buy_ratio:
        reasons.append("weak_buy_consensus")
    if pd.notna(row.get("pb")) and row.get("pb") > 12:
        reasons.append("high_pb_risk")
    if pd.notna(row.get("price_to_fcf")) and row.get("price_to_fcf") <= 0:
        reasons.append("non_positive_fcf_yield_proxy")

    buy_gate = (
        not hard_reasons
        and _valid_positive(peg)
        and peg <= config.buy_peg_max
        and _valid_positive(growth_pct)
        and config.min_growth_pct <= growth_pct <= config.max_growth_pct
        and _valid_positive(pe_ttm)
        and pe_ttm <= config.max_pe
        and _valid_positive(row.get("latest_net_profit"))
        and _valid_positive(row.get("recommendations_num"))
        and row.get("recommendations_num") >= config.min_recommendations
        and pd.notna(row.get("buy_ratio"))
        and row.get("buy_ratio") >= config.min_buy_ratio
        and lynch_score >= config.buy_score_min
    )
    watch_gate = (
        not any(reason in hard_reasons for reason in ["missing_pe", "non_positive_pe", "missing_growth", "non_positive_growth"])
        and _valid_positive(peg)
        and peg <= config.watch_peg_max
        and lynch_score >= config.watch_score_min
    )
    if buy_gate:
        signal = "buy"
    elif watch_gate:
        signal = "watch"
    else:
        signal = "avoid"

    if signal == "buy":
        risk_level = "low" if not reasons else "medium"
    elif hard_reasons:
        risk_level = "high"
    else:
        risk_level = "medium"

    all_reasons = hard_reasons + reasons
    data_quality_score = 100.0
    data_quality_score -= 20.0 * len(hard_reasons)
    data_quality_score -= 5.0 * len(reasons)
    if peg_source != "panda_curr_peg":
        data_quality_score -= 5.0
    data_quality_score = round(max(0.0, min(100.0, data_quality_score)), 2)
    position_hint = 0.0
    if signal == "buy":
        position_hint = round(min(config.max_position_pct, config.max_position_pct * lynch_score / 100.0), 4)

    return {
        "trade_date": trade_date,
        "build_id": BUILD_ID,
        "build_name": BUILD_NAME,
        "asset_type": "stock",
        "symbol": row.get("symbol"),
        "signal": signal,
        "lynch_score": lynch_score,
        "risk_level": risk_level,
        "position_hint_pct": position_hint,
        "peg": round(float(peg), 6) if pd.notna(peg) else float("nan"),
        "peg_source": peg_source,
        "peg_raw": row.get("peg_raw"),
        "pe_ttm": pe_ttm,
        "profit_growth_pct": growth_pct,
        "growth_source": row.get("growth_source"),
        "revenue_growth_pct": row.get("revenue_growth_pct"),
        "eps_growth_pct": row.get("eps_growth_pct"),
        "latest_quarter": row.get("latest_quarter"),
        "financial_report_date": row.get("financial_report_date"),
        "latest_net_profit": row.get("latest_net_profit"),
        "latest_operating_revenue": row.get("latest_operating_revenue"),
        "latest_operating_cashflow": row.get("latest_operating_cashflow"),
        "ocf_to_net_profit": row.get("ocf_to_net_profit"),
        "pb": row.get("pb"),
        "cash_to_mcap": row.get("cash_to_mcap"),
        "price_to_fcf": row.get("price_to_fcf"),
        "price_to_ocf": row.get("price_to_ocf"),
        "ev_to_rev": row.get("ev_to_rev"),
        "recommendations_num": row.get("recommendations_num"),
        "buy_ratio": row.get("buy_ratio"),
        "sell_ratio": row.get("sell_ratio"),
        "analyst_score": row.get("analyst_score"),
        "target_mean": row.get("target_mean"),
        "target_median": row.get("target_median"),
        "peg_score": peg_score,
        "growth_score": growth_score,
        "valuation_score": valuation_score,
        "quality_score": quality_score,
        "consensus_score": consensus_score,
        "block_reason": ";".join(all_reasons),
        "data_quality_score": data_quality_score,
        "market_finance_date": row.get("market_finance_date"),
        "source_data_date": row.get("market_finance_date") or row.get("financial_report_date"),
        "data_version": config.data_version,
        "update_time": update_time,
    }


def build_lynch_peg_signals(
    recommendation_data: Any,
    market_finance_data: Any,
    fina_reports_data: Any,
    config: LynchPegConfig | None = None,
) -> pd.DataFrame:
    config = config or LynchPegConfig()
    mkt = normalize_market_finance(market_finance_data, as_of_date=config.as_of_date)
    rec = normalize_recommendation(recommendation_data)
    fina = normalize_fina_reports(fina_reports_data, as_of_date=config.as_of_date)

    merged = mkt.merge(fina, on="symbol", how="outer").merge(rec, on="symbol", how="left")
    if merged.empty:
        raise ValueError("合并后无可评分股票")

    trade_date = _normalize_date_value(config.as_of_date)
    if not trade_date:
        dated = merged["market_finance_date"].dropna().astype(str)
        trade_date = sorted([d for d in dated if d])[-1] if not dated.empty else datetime.now().strftime("%Y-%m-%d")
    update_time = datetime.now().isoformat(timespec="seconds")
    records = [_evaluate_row(row, config, trade_date, update_time) for _, row in merged.iterrows()]
    result = pd.DataFrame.from_records(records)
    result = result.sort_values(
        ["trade_date", "signal", "lynch_score", "peg"],
        ascending=[True, True, False, True],
        na_position="last",
    ).reset_index(drop=True)
    signal_order = {"buy": 0, "watch": 1, "avoid": 2}
    result["_signal_order"] = result["signal"].map(signal_order).fillna(9)
    result = result.sort_values(["_signal_order", "lynch_score", "peg"], ascending=[True, False, True], na_position="last")
    result = result.drop(columns=["_signal_order"]).reset_index(drop=True)
    result["score_rank"] = result["lynch_score"].rank(method="first", ascending=False).astype(int)
    return result


def _symbols_arg(symbols: Any) -> list[str] | None:
    if symbols is None:
        return None
    if isinstance(symbols, str):
        values = [item.strip() for item in symbols.split(",") if item.strip()]
    else:
        values = [str(item).strip() for item in symbols if str(item).strip()]
    return values or None


def _ensure_a_share_market(market: str) -> str:
    value = (market or "cn").lower()
    if value not in {"cn", "a", "ashare"}:
        raise ValueError("当前项目按最新接口文档只支持 A 股 market=cn/a/ashare")
    return "cn"


def _compact_date(value: Any) -> str:
    normalized = _normalize_date_value(value)
    if not normalized:
        raise ValueError(f"日期无法解析: {value}")
    return normalized.replace("-", "")[:8]


def _date_minus_days(value: Any, days: int) -> str:
    dt = pd.to_datetime(_compact_date(value), format="%Y%m%d") - timedelta(days=days)
    return dt.strftime("%Y%m%d")


def _end_quarter_from_date(value: Any) -> str:
    parsed = pd.to_datetime(_compact_date(value), format="%Y%m%d")
    quarter = (int(parsed.month) - 1) // 3 + 1
    return f"{int(parsed.year)}q{quarter}"


def _chunks(values: list[str], size: int):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _call_with_fields_fallback(func, fields: list[str], **kwargs) -> pd.DataFrame:
    try:
        return func(fields=fields, **kwargs)
    except Exception:
        return func(fields=[], **kwargs)


def _fetch_by_chunks(func, symbols: list[str], chunk_size: int, fields: list[str], label: str, **kwargs) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    total = math.ceil(len(symbols) / chunk_size) if symbols else 0
    for idx, chunk in enumerate(_chunks(symbols, chunk_size), start=1):
        print(f"{label}: chunk {idx}/{total}, symbols={len(chunk)}")
        df = _call_with_fields_fallback(func, fields=fields, symbol=chunk, **kwargs)
        if df is not None and not df.empty:
            frames.append(pd.DataFrame(df))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _fetch_factor_by_chunks(func, symbols: list[str], chunk_size: int, factors: list[str], label: str, **kwargs) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    total = math.ceil(len(symbols) / chunk_size) if symbols else 0
    for idx, chunk in enumerate(_chunks(symbols, chunk_size), start=1):
        print(f"{label}: chunk {idx}/{total}, symbols={len(chunk)}")
        df = func(symbol=chunk, factors=factors, **kwargs)
        if df is not None and not df.empty:
            frames.append(pd.DataFrame(df))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _load_a_share_symbols(panda_data, symbols: list[str] | None, as_of_date: str, exchange: str, max_universe: int | None) -> list[str]:
    if symbols:
        return symbols[:max_universe] if max_universe else symbols
    listed = panda_data.get_trade_list(date=as_of_date, exchange=exchange)
    df = pd.DataFrame(listed)
    if df.empty or "symbol" not in df.columns:
        raise ValueError(f"get_trade_list 在 date={as_of_date}, exchange={exchange} 未返回有效 A 股股票池")
    out = df["symbol"].astype(str).str.strip()
    out = out[out.ne("")].drop_duplicates().sort_values().tolist()
    return out[:max_universe] if max_universe else out


def _period_end_from_quarter(quarter: Any) -> str:
    qi = _quarter_to_index(quarter)
    if qi is None:
        return ""
    year = (qi - 1) // 4
    q = qi - year * 4
    month_day = {1: "0331", 2: "0630", 3: "0930", 4: "1231"}[q]
    return f"{year}{month_day}"


def adapt_a_share_reports_for_build(reports: pd.DataFrame) -> pd.DataFrame:
    if reports.empty:
        return pd.DataFrame()
    required = {"symbol", "date", "quarter"}
    missing = required - set(reports.columns)
    if missing:
        raise ValueError(f"A股财报数据缺字段: {sorted(missing)}")
    out = pd.DataFrame()
    out["symbol"] = reports["symbol"].astype(str)
    out["date"] = reports["date"].astype(str).str.slice(0, 8)
    out["quarter"] = reports["quarter"].astype(str)
    out["period_end_date"] = out["quarter"].map(_period_end_from_quarter)
    out["operating_revenue"] = pd.to_numeric(reports.get("is_revenue"), errors="coerce")
    out["np_parent_owners"] = pd.to_numeric(reports.get("is_n_income_attr_p"), errors="coerce")
    out["net_profit_cut"] = pd.to_numeric(reports.get("is_net_after_nr"), errors="coerce")
    out["net_operate_cashflow"] = pd.to_numeric(reports.get("cfs_net_cash_operating"), errors="coerce")
    out["basic_eps"] = pd.to_numeric(reports.get("is_basic_eps"), errors="coerce")
    return out


def _latest_factor_by_symbol(factor: pd.DataFrame, score_date: str) -> pd.DataFrame:
    if factor.empty:
        return pd.DataFrame(columns=["symbol", "date", "market_cap"])
    required = {"symbol", "date", "market_cap"}
    missing = required - set(factor.columns)
    if missing:
        raise ValueError(f"get_factor 数据缺字段: {sorted(missing)}")
    out = factor.copy()
    out["symbol"] = out["symbol"].astype(str)
    out["date"] = out["date"].astype(str).str.slice(0, 8)
    out["market_cap"] = pd.to_numeric(out["market_cap"], errors="coerce")
    out = out[(out["date"] <= score_date) & out["market_cap"].notna() & (out["market_cap"] > 0)]
    if out.empty:
        return pd.DataFrame(columns=["symbol", "date", "market_cap"])
    return out.sort_values(["symbol", "date"]).drop_duplicates("symbol", keep="last")


def _latest_report_panel(reports: pd.DataFrame, score_date: str) -> pd.DataFrame:
    if reports.empty:
        return pd.DataFrame()
    required = {"symbol", "date", "quarter"}
    missing = required - set(reports.columns)
    if missing:
        raise ValueError(f"A股财报数据缺字段: {sorted(missing)}")
    out = reports.copy()
    out["symbol"] = out["symbol"].astype(str)
    out["date"] = out["date"].astype(str).str.slice(0, 8)
    out["quarter"] = out["quarter"].astype(str)
    out["quarter_index"] = out["quarter"].map(_quarter_to_index)
    if "if_adjusted" in out.columns:
        out["if_adjusted"] = pd.to_numeric(out["if_adjusted"], errors="coerce").fillna(9)
    else:
        out["if_adjusted"] = 9
    out = out[(out["date"] <= score_date) & out["quarter_index"].notna()]
    if out.empty:
        return out
    return out.sort_values(["symbol", "quarter_index", "date", "if_adjusted"]).drop_duplicates(
        ["symbol", "quarter_index"],
        keep="last",
    )


def _value_map(panel: pd.DataFrame, column: str) -> dict[tuple[str, int], float]:
    if column not in panel.columns:
        return {}
    values = pd.to_numeric(panel[column], errors="coerce")
    return {
        (str(symbol), int(qi)): float(value)
        for symbol, qi, value in zip(panel["symbol"], panel["quarter_index"], values)
        if pd.notna(value)
    }


def _ttm_from_ytd(value_by_quarter: dict[tuple[str, int], float], symbol: str, quarter_index: int) -> float:
    current = value_by_quarter.get((symbol, quarter_index))
    if current is None or pd.isna(current):
        return float("nan")
    quarter_num = quarter_index - ((quarter_index - 1) // 4) * 4
    if quarter_num == 4:
        return float(current)
    prev_year_q4 = quarter_index - quarter_num
    prev_same_quarter = quarter_index - 4
    q4_value = value_by_quarter.get((symbol, prev_year_q4))
    same_q_value = value_by_quarter.get((symbol, prev_same_quarter))
    if q4_value is None or same_q_value is None or pd.isna(q4_value) or pd.isna(same_q_value):
        return float("nan")
    return float(current) + float(q4_value) - float(same_q_value)


def derive_a_share_market_finance(factor: pd.DataFrame, reports: pd.DataFrame, score_date: str) -> pd.DataFrame:
    factor_latest = _latest_factor_by_symbol(factor, score_date)
    panel = _latest_report_panel(reports, score_date)
    if factor_latest.empty or panel.empty:
        return pd.DataFrame(columns=["symbol", "date", "period_end_date", "pe_ttm"])

    latest_reports = panel.sort_values(["symbol", "quarter_index", "date"]).drop_duplicates("symbol", keep="last")
    profit_map = _value_map(panel, "is_net_after_nr")
    profit_raw_map = _value_map(panel, "is_n_income_attr_p")
    ocf_map = _value_map(panel, "cfs_net_cash_operating")
    revenue_map = _value_map(panel, "is_revenue")

    rows: list[dict[str, Any]] = []
    factor_by_symbol = factor_latest.set_index("symbol")
    for _, report in latest_reports.iterrows():
        symbol = str(report["symbol"])
        if symbol not in factor_by_symbol.index:
            continue
        quarter_index = int(report["quarter_index"])
        market_cap = float(factor_by_symbol.loc[symbol, "market_cap"])
        net_profit_ttm = _ttm_from_ytd(profit_map, symbol, quarter_index)
        if pd.isna(net_profit_ttm):
            net_profit_ttm = _ttm_from_ytd(profit_raw_map, symbol, quarter_index)
        ocf_ttm = _ttm_from_ytd(ocf_map, symbol, quarter_index)
        revenue_ttm = _ttm_from_ytd(revenue_map, symbol, quarter_index)
        equity = pd.to_numeric(pd.Series([report.get("bs_total_hldr_eqy_exc_min_int")]), errors="coerce").iloc[0]
        cash = pd.to_numeric(pd.Series([report.get("bs_money_cap")]), errors="coerce").iloc[0]

        rows.append({
            "symbol": symbol,
            "date": score_date,
            "period_end_date": _period_end_from_quarter(report["quarter"]),
            "market_cap": market_cap,
            "pe_ttm": market_cap / net_profit_ttm if pd.notna(net_profit_ttm) and net_profit_ttm > 0 else float("nan"),
            "pb": market_cap / equity if pd.notna(equity) and equity > 0 else float("nan"),
            "cash_to_mcap": cash / market_cap if pd.notna(cash) and market_cap > 0 else float("nan"),
            "price_to_ocf": market_cap / ocf_ttm if pd.notna(ocf_ttm) and ocf_ttm > 0 else float("nan"),
            "ev_to_rev": market_cap / revenue_ttm if pd.notna(revenue_ttm) and revenue_ttm > 0 else float("nan"),
        })
    return pd.DataFrame(rows)


def neutral_recommendation(symbols: list[str]) -> pd.DataFrame:
    return pd.DataFrame({
        "symbol": symbols,
        "strong_buy_num": 0.0,
        "buy_num": 0.0,
        "hold": 0.0,
        "sell_num": 0.0,
        "strong_sell_num": 0.0,
        "no_opinion_num": 0.0,
        "recommendations_num": 0.0,
        "mean": float("nan"),
        "median": float("nan"),
    })


def _get_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"请先设置环境变量 {name}")
    return value


def load_panda_data(input_data: dict[str, Any], config: LynchPegConfig) -> dict[str, Any]:
    import panda_data

    username = _get_env("PANDA_DATA_USERNAME")
    password = _get_env("PANDA_DATA_PASSWORD")
    panda_data.init_token(username=username, password=password)

    market = _ensure_a_share_market(input_data.get("market", config.market))
    as_of = _normalize_date_value(input_data.get("as_of_date", config.as_of_date)) or datetime.now().strftime("%Y-%m-%d")
    as_of_compact = as_of.replace("-", "")
    start_date = _date_minus_days(as_of_compact, 40)
    symbols = _load_a_share_symbols(
        panda_data=panda_data,
        symbols=_symbols_arg(input_data.get("symbols", input_data.get("symbol"))),
        as_of_date=as_of_compact,
        exchange=input_data.get("exchange", config.exchange),
        max_universe=input_data.get("max_universe", config.max_universe),
    )
    if not symbols:
        raise ValueError("A 股股票池为空")
    chunk_size = int(input_data.get("chunk_size", config.chunk_size))
    start_quarter = input_data.get("start_quarter", config.start_quarter)
    end_quarter = input_data.get("end_quarter", config.end_quarter) or _end_quarter_from_date(as_of_compact)

    factor = _fetch_factor_by_chunks(
        panda_data.get_factor,
        symbols,
        chunk_size,
        ["market_cap"],
        "factor_market_cap",
        start_date=start_date,
        end_date=as_of_compact,
        type="stock",
        index_component=input_data.get("indicator", ""),
    )
    raw_fina_reports = _fetch_by_chunks(
        panda_data.get_fina_reports,
        symbols,
        chunk_size,
        input_data.get("fina_report_fields", A_SHARE_REPORT_FIELDS),
        "fina_reports",
        date=as_of_compact,
        start_quarter=start_quarter,
        end_quarter=end_quarter,
        is_latest=input_data.get("is_latest", False),
    )
    recommendation = neutral_recommendation(symbols)
    market_finance = derive_a_share_market_finance(factor, raw_fina_reports, as_of_compact)
    fina_reports = adapt_a_share_reports_for_build(raw_fina_reports)
    return {
        "recommendation": recommendation,
        "market_finance": market_finance,
        "fina_reports": fina_reports,
        "as_of_date": as_of,
        "market": market,
    }


def validate_input(input_data: Any) -> None:
    if not isinstance(input_data, dict):
        raise TypeError("input_data 必须是 dict")
    if input_data.get("load_from_panda"):
        return
    required = ("recommendation", "market_finance", "fina_reports")
    missing = [name for name in required if name not in input_data]
    if missing:
        raise ValueError(f"input_data 缺少字段: {missing}")
    for name in required:
        _as_frame(input_data[name], name, required=True)


def run(input_data: dict[str, Any], config: dict[str, Any] | LynchPegConfig | None = None) -> dict[str, Any]:
    cfg = _config_from(config)
    if not isinstance(input_data, dict):
        validate_input(input_data)
    prepared = dict(input_data)
    if cfg.load_from_panda:
        prepared["load_from_panda"] = True
    validate_input(prepared)
    if prepared.get("load_from_panda"):
        loaded = load_panda_data(prepared, cfg)
        prepared = {**prepared, **loaded}
        cfg = _config_from({**asdict(cfg), "as_of_date": prepared.get("as_of_date", cfg.as_of_date)})

    if prepared.get("as_of_date") and not cfg.as_of_date:
        cfg = _config_from({**asdict(cfg), "as_of_date": prepared["as_of_date"]})

    signals = build_lynch_peg_signals(
        recommendation_data=prepared["recommendation"],
        market_finance_data=prepared["market_finance"],
        fina_reports_data=prepared["fina_reports"],
        config=cfg,
    )
    summary = {
        "row_count": int(len(signals)),
        "buy_count": int((signals["signal"] == "buy").sum()),
        "watch_count": int((signals["signal"] == "watch").sum()),
        "avoid_count": int((signals["signal"] == "avoid").sum()),
        "data_version": cfg.data_version,
    }
    return {"signals": signals, "summary": summary, "config": asdict(cfg)}


def sample_input() -> dict[str, Any]:
    recommendation = pd.DataFrame([
        {"symbol": "GOOD", "strong_buy_num": 5, "buy_num": 5, "hold": 1, "sell_num": 0, "strong_sell_num": 0, "recommendations_num": 11},
        {"symbol": "WATCH", "strong_buy_num": 1, "buy_num": 2, "hold": 3, "sell_num": 0, "strong_sell_num": 0, "recommendations_num": 6},
        {"symbol": "BAD", "strong_buy_num": 0, "buy_num": 1, "hold": 5, "sell_num": 3, "strong_sell_num": 1, "recommendations_num": 10},
    ])
    market_finance = pd.DataFrame([
        {"symbol": "GOOD", "date": "20260717", "period_end_date": "20260331", "curr_peg_ttm": 0.72, "curr_pe_dil_excl_ttm": 18.0, "curr_pb": 4.0, "curr_cash_to_mcap_ratio": 0.12, "curr_price_to_fcf_pershr_ttm": 25.0},
        {"symbol": "WATCH", "date": "20260717", "period_end_date": "20260331", "curr_peg_ttm": 1.35, "curr_pe_dil_excl_ttm": 35.0, "curr_pb": 8.0, "curr_cash_to_mcap_ratio": 0.03, "curr_price_to_fcf_pershr_ttm": 60.0},
        {"symbol": "BAD", "date": "20260717", "period_end_date": "20260331", "curr_peg_ttm": 3.0, "curr_pe_dil_excl_ttm": 80.0, "curr_pb": 15.0, "curr_cash_to_mcap_ratio": 0.0, "curr_price_to_fcf_pershr_ttm": -10.0},
    ])
    fina_reports = pd.DataFrame([
        {"symbol": "GOOD", "date": "20250425", "quarter": "2025q1", "operating_revenue": 400.0, "net_profit_cut": 100.0, "np_parent_owners": 105.0, "net_operate_cashflow": 90.0, "eps_cut_epscut": 1.00},
        {"symbol": "GOOD", "date": "20260425", "quarter": "2026q1", "operating_revenue": 500.0, "net_profit_cut": 128.0, "np_parent_owners": 132.0, "net_operate_cashflow": 135.0, "eps_cut_epscut": 1.28},
        {"symbol": "WATCH", "date": "20250425", "quarter": "2025q1", "operating_revenue": 600.0, "net_profit_cut": 100.0, "np_parent_owners": 104.0, "net_operate_cashflow": 70.0, "eps_cut_epscut": 1.00},
        {"symbol": "WATCH", "date": "20260425", "quarter": "2026q1", "operating_revenue": 660.0, "net_profit_cut": 120.0, "np_parent_owners": 125.0, "net_operate_cashflow": 30.0, "eps_cut_epscut": 1.15},
        {"symbol": "BAD", "date": "20250425", "quarter": "2025q1", "operating_revenue": 500.0, "net_profit_cut": 100.0, "np_parent_owners": 100.0, "net_operate_cashflow": 40.0, "eps_cut_epscut": 1.00},
        {"symbol": "BAD", "date": "20260425", "quarter": "2026q1", "operating_revenue": 480.0, "net_profit_cut": 90.0, "np_parent_owners": 88.0, "net_operate_cashflow": -20.0, "eps_cut_epscut": 0.90},
    ])
    return {
        "as_of_date": "2026-07-18",
        "recommendation": recommendation,
        "market_finance": market_finance,
        "fina_reports": fina_reports,
    }


def _json_default(value: Any) -> Any:
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if pd.isna(value):
        return None
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Peter Lynch PEG growth stock BUILD")
    parser.add_argument("--live", action="store_true", help="Use PandaAI data instead of offline sample input")
    parser.add_argument("--symbol", default=None, help="Stock symbols, comma-separated")
    parser.add_argument("--market", default="cn", help="A-share market code: cn/a/ashare")
    parser.add_argument("--exchange", default="SH", help="A-share listing exchange used when symbol is empty")
    parser.add_argument("--max-universe", type=int, default=None, help="Limit A-share universe size for live smoke runs")
    parser.add_argument("--date", default=None, help="As-of date, YYYYMMDD or YYYY-MM-DD")
    parser.add_argument("--output-dir", default=None, help="Optional directory to write lynch_peg_signals.parquet")
    args = parser.parse_args()

    if args.live:
        input_data = {
            "load_from_panda": True,
            "symbols": _symbols_arg(args.symbol),
            "market": args.market,
            "exchange": args.exchange,
            "max_universe": args.max_universe,
            "as_of_date": args.date,
        }
        result = run(
            input_data,
            config={
                "load_from_panda": True,
                "market": args.market,
                "exchange": args.exchange,
                "max_universe": args.max_universe,
                "as_of_date": args.date,
            },
        )
    else:
        input_data = sample_input()
        result = run(input_data)

    signals = result["signals"]
    if args.output_dir:
        output_dir = Path(args.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        signals.to_parquet(output_dir / "lynch_peg_signals.parquet", index=False)

    display_cols = [
        "trade_date",
        "symbol",
        "signal",
        "lynch_score",
        "peg",
        "pe_ttm",
        "profit_growth_pct",
        "buy_ratio",
        "risk_level",
        "block_reason",
    ]
    print(signals[display_cols].to_string(index=False))
    print(json.dumps(result["summary"], ensure_ascii=False, default=_json_default))


if __name__ == "__main__":
    main()
