from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


SCRIPT_DIR = Path(__file__).resolve().parent
ALPHA_DIR = SCRIPT_DIR.parent
DATA_DIR = ALPHA_DIR / "data"


FACTOR_ID = "F11_SEAT_ENSEMBLE_20d"
FACTOR_NAME = "席位集中度+增量ensemble-20d"
DATA_VERSION = "ens_dynamic_conc_v1"
DEFAULT_START = "2024-06-01"
DEFAULT_END = "2026-06-22"
DEFAULT_OUTPUT = ALPHA_DIR / "factor_f11_seat_ensemble_20d.parquet"
POSITION_CACHE_DIR = DATA_DIR / "posi_cache_f12_institutional_concentration"
DEFAULT_COMPONENT_DETAIL = DATA_DIR / "f13_inc_vs_old_detail.csv"
DEFAULT_SYMBOLS = [
    "IC",
    "PS",
    "SI",
    "IF",
    "LC",
    "AD",
    "AO",
    "JD",
    "AG",
    "CJ",
    "BR",
    "TS",
    "Y",
    "UR",
    "AU",
    "T",
    "PX",
    "V",
    "AP",
    "SP",
    "RS",
    "IH",
    "TF",
    "C",
    "PK",
    "PF",
    "M",
    "J",
    "LG",
    "PL",
    "TL",
    "TA",
    "NI",
    "I",
    "CS",
    "IM",
    "FU",
    "RB",
    "SF",
    "JM",
    "BU",
    "PB",
    "OP",
    "RU",
    "FG",
    "SS",
    "PR",
    "SR",
    "SM",
    "OI",
    "AL",
    "SA",
]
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
    "conc_reversal_component",
    "inc_momentum_component",
    "conc_weight",
    "inc_weight",
    "signal_oi_accel",
    "signal_vol_gated",
    "signal_cs",
]


POSITION_COLUMNS = [
    "symbol",
    "trade_date",
    "rank",
    "broker",
    "long_position",
    "long_change",
    "short_position",
    "short_change",
    "volume",
    "total_position",
    "net_position",
    "net_change",
]
DEFAULT_MAX_RANK = 20
DEFAULT_ZSCORE_WINDOW = 60
DEFAULT_SIGNAL_THRESHOLD = 0.5
MAJOR_BROKER_KEYWORDS = (
    "中信",
    "国泰君安",
    "永安",
    "浙商",
    "海通",
    "申万",
    "广发",
    "招商",
    "光大",
    "方正中期",
    "国投安信",
    "中粮",
    "南华",
    "中泰",
    "建信",
    "五矿",
    "银河",
    "东证",
    "华泰",
    "兴证",
    "国信",
)


def read_table(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    if p.suffix.lower() in {".parquet", ".pq"}:
        return pd.read_parquet(p)
    if p.suffix.lower() == ".csv":
        return pd.read_csv(p)
    raise ValueError(f"Unsupported file type: {p.suffix}")


def _empty_position_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=POSITION_COLUMNS)


def _safe_ratio(numerator: Any, denominator: Any) -> float:
    if pd.isna(numerator) or pd.isna(denominator) or float(denominator) == 0.0:
        return np.nan
    return float(numerator) / float(denominator)


def _rolling_zscore(series: pd.Series, window: int) -> pd.Series:
    values = pd.to_numeric(series, errors="coerce")
    min_periods = max(5, int(window) // 4)
    mean = values.rolling(int(window), min_periods=min_periods).mean()
    std = values.rolling(int(window), min_periods=min_periods).std()
    return (values - mean) / std.replace(0.0, np.nan)


def _map_zscore_to_unit(values: pd.Series) -> pd.Series:
    return ((values.clip(-2.0, 2.0) / 2.0) + 1.0).div(2.0).clip(0.0, 1.0)


def _rolling_positive_ratio(values: pd.Series, window: int) -> pd.Series:
    return values.gt(0).astype(float).rolling(window, min_periods=1).mean().clip(0.0, 1.0)


def _rolling_direction_consistency(values: pd.Series, window: int) -> pd.Series:
    signs = np.sign(values.fillna(0.0)).replace(0.0, np.nan)
    counts = signs.rolling(window, min_periods=1).count().replace(0.0, np.nan)
    return signs.rolling(window, min_periods=1).sum().abs().div(counts).fillna(0.0).clip(0.0, 1.0)


def _extract_product_symbol(symbol: Any) -> str:
    match = re.match(r"^\s*([A-Za-z]+)", str(symbol))
    return (match.group(1) if match else str(symbol)).upper()


def _select_numeric_column(data: pd.DataFrame, candidates: tuple[str, ...]) -> pd.Series:
    lower_lookup = {str(col).lower(): col for col in data.columns}
    for candidate in candidates:
        original = lower_lookup.get(candidate.lower())
        if original is not None:
            return pd.to_numeric(data[original], errors="coerce")
    return pd.Series(np.nan, index=data.index, dtype=float)


def _infer_rank_side(data: pd.DataFrame) -> pd.Series:
    side = pd.Series("", index=data.index, dtype=object)
    for col in ("rank_side", "position_type", "type", "side"):
        if col in data.columns:
            raw = data[col].astype(str).str.lower()
            side = side.mask(raw.str.contains("long|多", regex=True), "long")
            side = side.mask(raw.str.contains("short|空", regex=True), "short")
    last = "long"
    values: list[str] = []
    for item in side.astype(str).tolist():
        if item in {"long", "short"}:
            last = item
        values.append(last)
    return pd.Series(values, index=data.index, dtype=object)


def _normalize_rank_side_columns(df: pd.DataFrame, fallback_symbol: str | None = None) -> pd.DataFrame:
    data = df.copy()
    lower_lookup = {str(col).lower(): col for col in data.columns}
    rename_map = {
        "underlying": "symbol",
        "underlying_symbol": "symbol",
        "variety": "symbol",
        "instrument": "symbol",
        "contract": "symbol",
        "date": "trade_date",
        "trade_dt": "trade_date",
        "trading_date": "trade_date",
        "datetime": "trade_date",
        "rank_no": "rank",
        "rank_num": "rank",
        "ranking": "rank",
        "broker_name": "broker",
        "member_name": "broker",
        "company": "broker",
        "party_name": "broker",
        "long": "long_position",
        "long_posi": "long_position",
        "long_chg": "long_change",
        "short": "short_position",
        "short_posi": "short_position",
        "short_chg": "short_change",
        "vol": "volume",
    }
    for source, target in rename_map.items():
        original = lower_lookup.get(source.lower())
        if original is not None and target not in data.columns:
            data = data.rename(columns={original: target})

    if "symbol" not in data.columns and fallback_symbol is not None:
        data["symbol"] = fallback_symbol
    if "broker" not in data.columns:
        data["broker"] = "UNKNOWN"

    side = _infer_rank_side(data)
    position = _select_numeric_column(data, ("net_position", "position", "posi", "hold", "volume_position"))
    change = _select_numeric_column(data, ("net_position_change", "position_change", "change", "chg"))
    position_abs = position.abs()

    if "long_position" not in data.columns:
        data["long_position"] = position_abs.where(side.eq("long"), 0.0)
    if "short_position" not in data.columns:
        data["short_position"] = position_abs.where(side.eq("short"), 0.0)
    if "long_change" not in data.columns:
        data["long_change"] = change.where(side.eq("long"), 0.0)
    if "short_change" not in data.columns:
        data["short_change"] = change.where(side.eq("short"), 0.0)
    if "volume" not in data.columns:
        data["volume"] = _select_numeric_column(data, ("volume", "vol", "turnover")).fillna(0.0)
    return data


def normalize_f12_position_frame(
    df: pd.DataFrame | None,
    fallback_symbol: str | None = None,
    max_rank: int = DEFAULT_MAX_RANK,
) -> pd.DataFrame:
    """Normalize rank data to one row per product/date/broker."""
    if df is None or df.empty:
        return _empty_position_frame()
    data = _normalize_rank_side_columns(df, fallback_symbol=fallback_symbol)
    missing = {"symbol", "trade_date", "rank", "broker"} - set(data.columns)
    if missing:
        raise ValueError(f"席位持仓字段缺失: {sorted(missing)}")
    data["symbol"] = data["symbol"].map(_extract_product_symbol)
    data["trade_date"] = pd.to_datetime(data["trade_date"], errors="coerce")
    data["broker"] = data["broker"].astype(str).str.strip()
    for col in ("rank", "long_position", "long_change", "short_position", "short_change", "volume"):
        data[col] = pd.to_numeric(data[col], errors="coerce").fillna(0.0)
    data = data.dropna(subset=["trade_date"])
    data = data.loc[data["rank"].le(max_rank)].copy()
    if data.empty:
        return _empty_position_frame()
    agg = (
        data.groupby(["symbol", "trade_date", "broker"], as_index=False, sort=False)
        .agg(
            rank=("rank", "min"),
            long_position=("long_position", "sum"),
            long_change=("long_change", "sum"),
            short_position=("short_position", "sum"),
            short_change=("short_change", "sum"),
            volume=("volume", "sum"),
        )
    )
    agg["total_position"] = agg["long_position"].abs() + agg["short_position"].abs()
    agg["net_position"] = agg["long_position"] - agg["short_position"]
    agg["net_change"] = agg["long_change"] - agg["short_change"]
    agg = agg.loc[agg["total_position"].gt(0)].copy()
    if agg.empty:
        return _empty_position_frame()
    agg["rank"] = agg.groupby(["symbol", "trade_date"], sort=False)["total_position"].rank(
        method="first",
        ascending=False,
    )
    return agg.loc[:, POSITION_COLUMNS].sort_values(["symbol", "trade_date", "rank", "broker"]).reset_index(drop=True)


def build_seat_profile(position_data: pd.DataFrame) -> pd.DataFrame:
    data = normalize_f12_position_frame(position_data)
    if data.empty:
        return pd.DataFrame(columns=["symbol", "trade_date", "broker", "seat_category", "effective_weight"])
    profile = data[["symbol", "trade_date", "broker", "total_position", "net_change"]].copy()
    is_major = profile["broker"].astype(str).apply(lambda broker: any(keyword in broker for keyword in MAJOR_BROKER_KEYWORDS))
    grouped = profile.groupby(["symbol", "broker"], sort=False)
    avg_position = grouped["total_position"].transform(lambda s: s.rolling(20, min_periods=5).mean())
    scaled_change = profile["net_change"].abs().div(avg_position.replace(0.0, np.nan))
    behavior = (1.0 - scaled_change.groupby([profile["symbol"], profile["broker"]]).transform(lambda s: s.rolling(20, min_periods=5).mean())).clip(0.0, 1.0)
    static_conf = pd.Series(np.where(is_major, 0.70, 0.15), index=profile.index)
    profile["effective_weight"] = (static_conf * behavior.fillna(0.5)).clip(0.0, 1.0)
    profile["seat_category"] = np.where(profile["effective_weight"].ge(0.35), "behavior_major", "likely_retail")
    return profile[["symbol", "trade_date", "broker", "seat_category", "effective_weight"]]


class F12InstitutionalConcentration:
    def __init__(
        self,
        max_rank: int = DEFAULT_MAX_RANK,
        zscore_window: int = DEFAULT_ZSCORE_WINDOW,
        signal_threshold: float = DEFAULT_SIGNAL_THRESHOLD,
        use_cache: bool = False,
    ) -> None:
        del use_cache
        self.max_rank = int(max_rank)
        self.zscore_window = int(zscore_window)
        self.signal_threshold = float(signal_threshold)

    def compute_factor(self, position_data: pd.DataFrame) -> pd.DataFrame:
        data = normalize_f12_position_frame(position_data, max_rank=self.max_rank)
        if data.empty:
            return pd.DataFrame()
        profile = build_seat_profile(data)
        enriched = data.merge(profile, on=["symbol", "trade_date", "broker"], how="left")
        enriched["effective_weight"] = pd.to_numeric(enriched["effective_weight"], errors="coerce").fillna(0.0)
        enriched["is_major_for_f12"] = enriched["effective_weight"].ge(0.35)
        daily = self._compute_daily_state(enriched)
        return self._append_time_series_components(daily) if not daily.empty else pd.DataFrame()

    def _compute_daily_state(self, data: pd.DataFrame) -> pd.DataFrame:
        records: list[dict[str, Any]] = []
        for (symbol, trade_date), group in data.groupby(["symbol", "trade_date"], sort=False):
            ranked = group.loc[group["rank"].le(self.max_rank)].sort_values(["rank", "broker"])
            top5 = ranked.loc[ranked["rank"].le(5)]
            if top5.empty:
                continue
            total_long = ranked["long_position"].sum(min_count=1)
            total_short = ranked["short_position"].sum(min_count=1)
            top5_long = top5["long_position"].sum(min_count=1)
            top5_short = top5["short_position"].sum(min_count=1)
            long_cr5 = 0.0 if pd.isna(_safe_ratio(top5_long, total_long)) else float(_safe_ratio(top5_long, total_long))
            short_cr5 = 0.0 if pd.isna(_safe_ratio(top5_short, total_short)) else float(_safe_ratio(top5_short, total_short))
            dominant_side = "long" if long_cr5 >= short_cr5 else "short"
            side_change_col = "long_change" if dominant_side == "long" else "short_change"
            side_position_col = "long_position" if dominant_side == "long" else "short_position"
            major = ranked["is_major_for_f12"]
            aligned_major_count_dom = int((major & ranked[side_change_col].gt(0)).sum())
            top5_side_total = top5[side_position_col].sum(min_count=1)
            rank1_position = top5.sort_values(["rank", "broker"])[side_position_col].iloc[0]
            top1_share = 0.0 if pd.isna(_safe_ratio(rank1_position, top5_side_total)) else float(_safe_ratio(rank1_position, top5_side_total))
            records.append(
                {
                    "symbol": symbol,
                    "trade_date": trade_date,
                    "concentration": 0.0 if pd.isna(_safe_ratio(top5_long + top5_short, total_long + total_short)) else float(_safe_ratio(top5_long + top5_short, total_long + total_short)),
                    "long_cr5": long_cr5,
                    "short_cr5": short_cr5,
                    "dominant_cr5": max(long_cr5, short_cr5),
                    "cr5_gap": abs(long_cr5 - short_cr5),
                    "dominant_side": dominant_side,
                    "aligned_major_count_dom": aligned_major_count_dom,
                    "major_count_score": min(aligned_major_count_dom / 3.0, 1.0),
                    "major_share_score": 0.0 if pd.isna(_safe_ratio(top5.loc[top5["is_major_for_f12"], side_position_col].sum(min_count=1), top5_side_total)) else float(_safe_ratio(top5.loc[top5["is_major_for_f12"], side_position_col].sum(min_count=1), top5_side_total)),
                    "single_seat_penalty": max(0.0, (top1_share - 0.55) * 25.0),
                    "seat_type_quality": float(top5["effective_weight"].mean()) if pd.notna(top5["effective_weight"].mean()) else 0.0,
                    "major_net_change": float(ranked.loc[major, side_change_col].sum(min_count=1)) if major.any() else 0.0,
                }
            )
        return pd.DataFrame.from_records(records).sort_values(["symbol", "trade_date"]).reset_index(drop=True)

    def _append_time_series_components(self, daily: pd.DataFrame) -> pd.DataFrame:
        out = daily.copy()
        grouped = out.groupby("symbol", sort=False)
        out["cr5_change"] = grouped["dominant_cr5"].diff()
        out["major_share_change"] = grouped["major_share_score"].diff()
        out["top5_share_momentum"] = grouped["dominant_cr5"].diff(5)
        out["z_score_component"] = grouped["dominant_cr5"].transform(lambda s: _map_zscore_to_unit(_rolling_zscore(s, self.zscore_window)))
        out["momentum_score"] = grouped["top5_share_momentum"].transform(lambda s: _map_zscore_to_unit(_rolling_zscore(s, self.zscore_window)))
        out["cr5_abs_score"] = np.select([out["dominant_cr5"].ge(0.60), out["dominant_cr5"].ge(0.40)], [1.0, 0.6], default=0.2)
        out["concentration_state"] = (0.50 * out["cr5_abs_score"] + 0.25 * out["z_score_component"] + 0.25 * out["momentum_score"]).clip(0.0, 1.0)
        out["persistence_score"] = grouped["cr5_change"].transform(lambda s: _rolling_positive_ratio(s, 20))
        out["coalition_score"] = (0.45 * out["major_count_score"] + 0.25 * out["major_share_score"].clip(0.0, 1.0) + 0.20 * out["persistence_score"] + 0.05).clip(0.0, 1.0)
        out["side_dominance_score"] = (out["cr5_gap"] / 0.20).clip(0.0, 1.0)
        out["cr5_smoothness"] = grouped["cr5_change"].transform(lambda s: 1.0 / (1.0 + s.rolling(20, min_periods=1).std().fillna(0.0)))
        out["major_smoothness"] = grouped["major_share_change"].transform(lambda s: 1.0 / (1.0 + s.rolling(20, min_periods=1).std().fillna(0.0)))
        out["direction_consistency"] = grouped["major_net_change"].transform(lambda s: _rolling_direction_consistency(s, 20))
        out["control_quality"] = (out["cr5_smoothness"] * out["major_smoothness"] * out["persistence_score"] * out["direction_consistency"]).fillna(0.0).clip(0.0, 1.0)
        weighted = 0.30 * out["concentration_state"] + 0.25 * out["coalition_score"] + 0.15 * out["side_dominance_score"] + 0.15 * out["momentum_score"] + 0.10 * out["control_quality"] + 0.05 * out["seat_type_quality"].clip(0.0, 1.0)
        out["f12_v3_raw"] = 100.0 * weighted - out["single_seat_penalty"]
        out["f12_v3_score"] = out["f12_v3_raw"].clip(0.0, 100.0)
        out["f12_zscore"] = grouped["f12_v3_raw"].transform(lambda s: _rolling_zscore(s, self.zscore_window))
        out["signal"] = np.select([out["f12_zscore"].gt(self.signal_threshold), out["f12_zscore"].lt(-self.signal_threshold)], [1.0, -1.0], default=0.0)
        return out.replace([np.inf, -np.inf], np.nan).fillna({"control_quality": 0.0, "f12_v3_score": 0.0})


def compute_seat_daily_features(position_data: pd.DataFrame, max_rank: int) -> pd.DataFrame:
    profile = build_seat_profile(position_data)
    enriched = position_data.merge(profile, on=["symbol", "trade_date", "broker"], how="left")
    enriched["effective_weight"] = pd.to_numeric(enriched["effective_weight"], errors="coerce").fillna(0.0)
    enriched["is_major_for_f13"] = enriched["effective_weight"].ge(0.35)
    records: list[dict[str, Any]] = []
    for (symbol, trade_date), group in enriched.groupby(["symbol", "trade_date"], sort=False):
        ranked = group.loc[group["rank"].le(max_rank)].sort_values(["rank", "broker"])
        top5 = ranked.loc[ranked["rank"].le(5)]
        total_position = ranked["total_position"].abs().sum(min_count=1)
        churn_ratio = _safe_ratio(ranked["net_change"].abs().sum(min_count=1), total_position)
        leader = top5.head(1)
        records.append(
            {
                "symbol": symbol,
                "trade_date": trade_date,
                "daily_churn_ratio": 0.0 if pd.isna(churn_ratio) else float(churn_ratio),
                "leader_effective_weight": float(leader["effective_weight"].iloc[0]) if not leader.empty else 0.0,
                "seat_type_quality": float(top5["effective_weight"].mean()) if pd.notna(top5["effective_weight"].mean()) else 0.0,
                "major_net_change": float(ranked.loc[ranked["is_major_for_f13"], "net_change"].sum(min_count=1)) if ranked["is_major_for_f13"].any() else 0.0,
            }
        )
    return pd.DataFrame.from_records(records).sort_values(["symbol", "trade_date"]).reset_index(drop=True) if records else pd.DataFrame()


class F13MergedConcentration:
    def __init__(self, max_rank: int = DEFAULT_MAX_RANK, zscore_window: int = DEFAULT_ZSCORE_WINDOW, signal_threshold: float = DEFAULT_SIGNAL_THRESHOLD, quality_window: int = 20, momentum_window: int = 5) -> None:
        self.max_rank = int(max_rank)
        self.zscore_window = int(zscore_window)
        self.signal_threshold = float(signal_threshold)
        self.quality_window = int(quality_window)
        self.momentum_window = int(momentum_window)

    def compute_factor(self, position_data: pd.DataFrame) -> pd.DataFrame:
        data = normalize_f12_position_frame(position_data, max_rank=self.max_rank)
        if data.empty:
            return pd.DataFrame()
        f12 = F12InstitutionalConcentration(self.max_rank, self.zscore_window, self.signal_threshold).compute_factor(data)
        seat_daily = compute_seat_daily_features(data, self.max_rank)
        out = f12.merge(seat_daily, on=["symbol", "trade_date"], how="left", suffixes=("", "_seat"))
        grouped = out.groupby("symbol", sort=False)
        out["direction_sign"] = np.select([out["dominant_side"].eq("long") & out["cr5_gap"].ge(0.05), out["dominant_side"].eq("short") & out["cr5_gap"].ge(0.05)], [1.0, -1.0], default=0.0)
        out["cr5_change"] = grouped["dominant_cr5"].diff()
        out["persistence_score"] = grouped["cr5_change"].transform(lambda s: _rolling_positive_ratio(s, self.quality_window))
        out["cross_contract_score"] = 0.5
        out["low_churn_score"] = grouped["daily_churn_ratio"].transform(lambda s: 1.0 - s.rolling(self.quality_window, min_periods=1).mean()).clip(0.0, 1.0)
        out["leader_tracking_score"] = grouped["leader_effective_weight"].transform(lambda s: 1.0 - s.rolling(self.quality_window, min_periods=1).std().fillna(0.0)).clip(0.0, 1.0)
        out["sustainability_score"] = (0.35 * out["persistence_score"] + 0.25 * out["cross_contract_score"] + 0.20 * out["low_churn_score"] + 0.20 * out["leader_tracking_score"]).clip(0.0, 1.0)
        out["major_count_score"] = (out["aligned_major_count_dom"] / 3.0).clip(0.0, 1.0)
        out["direction_consistency"] = grouped["major_net_change"].transform(lambda s: _rolling_direction_consistency(s, self.quality_window))
        out["confirmation_score"] = (0.45 * out["major_count_score"] + 0.25 * out["seat_type_quality"].clip(0.0, 1.0) + 0.20 * out["direction_consistency"] + 0.10 * out["concentration_state"].clip(0.0, 1.0)).clip(0.0, 1.0)
        out["top5_share_momentum"] = grouped["dominant_cr5"].diff(self.momentum_window)
        out["downgrade_flag"] = out["aligned_major_count_dom"].lt(3) | out["top5_share_momentum"].lt(0) | out["control_quality"].lt(0.3) | out["single_seat_penalty"].gt(8.0)
        out.loc[out["downgrade_flag"], ["sustainability_score", "confirmation_score"]] *= 0.5
        out["f13_v3_raw"] = out["direction_sign"] * out["f12_v3_score"] * out["sustainability_score"] * out["confirmation_score"]
        out["f13_v3_signal"] = out["f13_v3_raw"]
        return out.replace([np.inf, -np.inf], np.nan).fillna(0.0)


def compute_daily_incremental_state(position_data: pd.DataFrame, max_rank: int) -> pd.DataFrame:
    records: list[dict[str, Any]] = []
    for (symbol, trade_date), group in position_data.groupby(["symbol", "trade_date"], sort=False):
        top5 = group.loc[group["rank"].le(min(5, max_rank))].sort_values(["rank", "broker"]).copy()
        if top5.empty:
            continue
        denominator = (top5["long_position"].abs() + top5["short_position"].abs()).replace(0.0, np.nan)
        top5["net_change_rate"] = (top5["long_change"] - top5["short_change"]).div(denominator).fillna(0.0)
        rank_weight = 1.0 / top5["rank"].clip(lower=1).astype(float)
        top5["rank_weight"] = rank_weight / rank_weight.sum()
        records.append(
            {
                "symbol": symbol,
                "trade_date": trade_date,
                "weighted_net_change_rate": float((top5["net_change_rate"] * top5["rank_weight"]).sum()),
                "top5_positive_change_share": float(top5["net_change_rate"].gt(0.0).mean()),
                "top5_negative_change_share": float(top5["net_change_rate"].lt(0.0).mean()),
            }
        )
    return pd.DataFrame.from_records(records).sort_values(["symbol", "trade_date"]).reset_index(drop=True) if records else pd.DataFrame()


class F13Incremental:
    def __init__(self, max_rank: int = DEFAULT_MAX_RANK, zscore_window: int = DEFAULT_ZSCORE_WINDOW, signal_threshold: float = DEFAULT_SIGNAL_THRESHOLD, observation_window: int = 20, change_threshold: float = 0.07) -> None:
        self.max_rank = int(max_rank)
        self.zscore_window = int(zscore_window)
        self.signal_threshold = float(signal_threshold)
        self.observation_window = int(observation_window)
        self.change_threshold = float(change_threshold)

    def compute_factor(self, position_data: pd.DataFrame) -> pd.DataFrame:
        data = normalize_f12_position_frame(position_data, max_rank=self.max_rank)
        if data.empty:
            return pd.DataFrame()
        f12 = F12InstitutionalConcentration(self.max_rank, self.zscore_window, self.signal_threshold).compute_factor(data)
        daily_change = compute_daily_incremental_state(data, self.max_rank)
        out = f12.merge(daily_change, on=["symbol", "trade_date"], how="left").sort_values(["symbol", "trade_date"]).reset_index(drop=True)
        out["direction_sign"] = np.select([out["dominant_side"].eq("long") & out["cr5_gap"].ge(0.05), out["dominant_side"].eq("short") & out["cr5_gap"].ge(0.05)], [1.0, -1.0], default=0.0)
        out["weighted_net_change_rate"] = pd.to_numeric(out["weighted_net_change_rate"], errors="coerce").fillna(0.0)
        out["aligned_daily_momentum"] = out["direction_sign"] * out["weighted_net_change_rate"]
        out["same_direction_share"] = np.select([out["direction_sign"].gt(0.0), out["direction_sign"].lt(0.0)], [out["top5_positive_change_share"], out["top5_negative_change_share"]], default=0.0)
        grouped = out.groupby("symbol", sort=False)
        rolling_sum = grouped["aligned_daily_momentum"].transform(lambda s: s.rolling(self.observation_window, min_periods=1).sum())
        out["net_position_momentum"] = rolling_sum.div(self.change_threshold).clip(0.0, 1.0).fillna(0.0)
        out["change_consistency"] = grouped["same_direction_share"].transform(lambda s: s.rolling(self.observation_window, min_periods=1).mean()).fillna(0.0)
        second_diff = grouped["aligned_daily_momentum"].transform(lambda s: s.diff().diff())
        accel_scale = max(self.change_threshold / max(self.observation_window, 1), 1e-9)
        out["acceleration"] = (0.5 + second_diff.div(accel_scale)).clip(0.0, 1.0).fillna(0.5)
        out["f13_inc_raw"] = out["direction_sign"] * out["net_position_momentum"] * out["change_consistency"] * out["acceleration"]
        out["f13_inc_signal"] = np.select([out["f13_inc_raw"].gt(self.change_threshold), out["f13_inc_raw"].lt(-self.change_threshold)], [1.0, -1.0], default=0.0)
        out["f13_inc_gated_signal"] = out["f13_inc_signal"]
        out["downgrade_flag"] = out["direction_sign"].eq(0.0) | out["net_position_momentum"].lt(self.change_threshold) | out["change_consistency"].lt(0.6) | out["acceleration"].lt(0.5)
        return out.replace([np.inf, -np.inf], np.nan).fillna(0.0)


def parse_symbols(value: str | None) -> list[str]:
    if value and value.strip():
        return [item.strip().upper() for item in value.split(",") if item.strip()]
    return load_default_symbols()


def load_default_symbols() -> list[str]:
    comparison = DATA_DIR / "f13_inc_vs_old_comparison.csv"
    if comparison.exists():
        table = pd.read_csv(comparison)
        selected = table[
            table["symbol"].ne("ALL")
            & table["variant"].eq("F13_INC_GATED")
            & table["horizon"].eq("20d")
        ].copy()
        if not selected.empty:
            selected = selected.sort_values(
                ["spearman_ic", "pearson_ic", "sharpe"],
                ascending=False,
            )
            symbols = selected["symbol"].dropna().astype(str).str.upper().head(52).tolist()
            if symbols:
                return symbols
    return list(DEFAULT_SYMBOLS)


def _latest_cache_file(symbol: str, start: str, end: str) -> Path | None:
    patterns = [
        f"rank_{symbol}_{start.replace('-', '')}_{end.replace('-', '')}_r20_*.parquet",
        f"rank_{symbol}_{start.replace('-', '')}_*_r20_*.parquet",
        f"rank_{symbol}_*_r20_*.parquet",
    ]
    candidates: list[Path] = []
    for pattern in patterns:
        candidates.extend(POSITION_CACHE_DIR.glob(pattern))
        if candidates:
            break
    return sorted(candidates, key=lambda path: path.stat().st_mtime, reverse=True)[0] if candidates else None


def load_position_data(
    input_posi_file: str = "",
    symbols: list[str] | None = None,
    start_date: str = DEFAULT_START,
    end_date: str = DEFAULT_END,
) -> pd.DataFrame:
    selected = symbols or load_default_symbols()
    if input_posi_file:
        frame = normalize_f12_position_frame(read_table(input_posi_file))
    else:
        frames: list[pd.DataFrame] = []
        missing: list[str] = []
        for symbol in selected:
            path = _latest_cache_file(symbol, start_date, end_date)
            if path is None:
                missing.append(symbol)
                continue
            normalized = normalize_f12_position_frame(pd.read_parquet(path), fallback_symbol=symbol)
            if not normalized.empty:
                frames.append(normalized)
        if missing:
            print(f"warning: missing position cache for symbols={missing}", file=sys.stderr)
        if not frames:
            raise FileNotFoundError("未找到席位持仓缓存，请传入 --input-posi-file")
        frame = pd.concat(frames, ignore_index=True, sort=False)

    out = normalize_f12_position_frame(frame)
    out["symbol"] = out["symbol"].astype(str).str.extract(r"^([A-Za-z]+)", expand=False).fillna(out["symbol"])
    out["symbol"] = out["symbol"].astype(str).str.upper()
    out["trade_date"] = pd.to_datetime(out["trade_date"], errors="coerce")
    out = out[out["symbol"].isin(selected)]
    out = out[out["trade_date"].between(pd.Timestamp(start_date), pd.Timestamp(end_date))]
    if out.empty:
        raise ValueError("席位持仓输入在指定品种和日期范围内为空")
    return out.sort_values(["symbol", "trade_date", "rank", "broker"]).reset_index(drop=True)


def _normalize_continuous(values: pd.Series) -> pd.Series:
    clean = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan)
    return np.tanh(clean.fillna(0.0) * 2.0)


def load_component_detail(path: str | Path = DEFAULT_COMPONENT_DETAIL) -> pd.DataFrame:
    component_path = Path(path)
    if not component_path.exists():
        raise FileNotFoundError(f"F11 组件明细不存在: {component_path}")
    return read_table(component_path)


def load_packaged_factor_sample(
    path: Path = DEFAULT_OUTPUT,
    symbols: list[str] | None = None,
    start_date: str = DEFAULT_START,
    end_date: str = DEFAULT_END,
) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"随包因子样例不存在: {path}")
    sample = pd.read_parquet(path).copy()
    sample["date"] = pd.to_datetime(sample["date"], errors="coerce")
    sample["symbol"] = sample["symbol"].astype(str).str.upper()
    if symbols:
        sample = sample[sample["symbol"].isin(symbols)]
    sample = sample[sample["date"].between(pd.Timestamp(start_date), pd.Timestamp(end_date))]
    for col in OUTPUT_COLUMNS:
        if col not in sample.columns:
            sample[col] = pd.NA
    return sample[OUTPUT_COLUMNS].sort_values(["symbol", "date"]).reset_index(drop=True)


def calculate_ensemble_from_components(
    components: pd.DataFrame,
    window: int = 20,
    symbols: list[str] | None = None,
    start_date: str = DEFAULT_START,
    end_date: str = DEFAULT_END,
) -> pd.DataFrame:
    required = {
        "symbol",
        "trade_date",
        "dominant_cr5",
        "control_quality",
        "f13_v3_raw",
        "f13_inc_raw",
        "change_consistency",
    }
    missing = required - set(components.columns)
    if missing:
        raise ValueError(f"F11 组件明细缺少字段: {sorted(missing)}")
    merged = components.copy()
    merged["symbol"] = merged["symbol"].astype(str).str.upper()
    merged["trade_date"] = pd.to_datetime(merged["trade_date"], errors="coerce")
    if symbols:
        merged = merged[merged["symbol"].isin(symbols)]
    merged = merged[merged["trade_date"].between(pd.Timestamp(start_date), pd.Timestamp(end_date))]
    if merged.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    control = pd.to_numeric(merged["control_quality"], errors="coerce").fillna(0.0).clip(0.0, 1.0)
    dominant_cr5 = pd.to_numeric(merged["dominant_cr5"], errors="coerce").fillna(0.0).clip(0.0, 1.0)
    # The formula floor is already 0.30. Only cap the INC side at 0.85 so the
    # concentration reversal component always keeps at least 15% influence.
    merged["inc_weight"] = (0.30 + 0.45 * control + 0.25 * dominant_cr5).clip(upper=0.85)
    merged["conc_weight"] = 1.0 - merged["inc_weight"]
    merged["conc_reversal_component"] = -pd.to_numeric(merged["f13_v3_raw"], errors="coerce").fillna(0.0)
    merged["inc_momentum_component"] = pd.to_numeric(merged["f13_inc_raw"], errors="coerce").fillna(0.0)
    merged["raw_signal"] = (
        merged["conc_weight"] * merged["conc_reversal_component"]
        + merged["inc_weight"] * merged["inc_momentum_component"]
    )
    merged["signal"] = _normalize_continuous(merged["raw_signal"]).clip(-1.0, 1.0)
    merged["factor_value"] = merged["raw_signal"]
    merged["score"] = ((merged["signal"] + 1.0) * 50.0).clip(0.0, 100.0).round(6)
    merged["rank"] = pd.NA
    merged["confidence"] = (
        merged["signal"].abs()
        * (0.50 + 0.25 * control + 0.25 * pd.to_numeric(merged["change_consistency"], errors="coerce").fillna(0.0))
    ).clip(0.0, 1.0).round(6)
    merged["date"] = pd.to_datetime(merged["trade_date"]).dt.strftime("%Y-%m-%d")
    merged["freq"] = "daily"
    merged["window"] = int(window)
    merged["factor_id"] = FACTOR_ID
    merged["factor_name"] = FACTOR_NAME
    merged["data_version"] = DATA_VERSION
    merged["signal_oi_accel"] = np.nan
    merged["signal_vol_gated"] = np.nan
    merged["signal_cs"] = np.nan
    return merged[OUTPUT_COLUMNS].sort_values(["symbol", "date"]).reset_index(drop=True)


def calculate_factor(position_data: pd.DataFrame, window: int = 20) -> pd.DataFrame:
    v3 = F13MergedConcentration(quality_window=window).compute_factor(position_data)
    inc = F13Incremental(observation_window=window).compute_factor(position_data)
    if v3.empty or inc.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    merge_cols = ["symbol", "trade_date"]
    components = v3.merge(
        inc[
            [
                *merge_cols,
                "f13_inc_raw",
                "f13_inc_signal",
                "net_position_momentum",
                "change_consistency",
                "acceleration",
                "f13_inc_gated_signal",
            ]
        ],
        on=merge_cols,
        how="inner",
    ).sort_values(merge_cols)
    return calculate_ensemble_from_components(components, window=window)


def write_output(factor: pd.DataFrame, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix.lower() == ".csv":
        factor.to_csv(output, index=False)
    else:
        factor.to_parquet(output, index=False)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="计算 F11 席位集中度+增量动态 ensemble 因子")
    parser.add_argument("--input-posi-file", default="", help="席位排名 CSV/parquet；默认读取本 skill data/ 下的席位缓存")
    parser.add_argument("--symbols", default="", help="逗号分隔品种；默认取本地 20d 历史结果前 52 个")
    parser.add_argument("--start-date", default=DEFAULT_START)
    parser.add_argument("--end-date", default=DEFAULT_END)
    parser.add_argument("--window", type=int, default=20)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--component-detail", default=str(DEFAULT_COMPONENT_DETAIL), help="已有 F11 组件明细 CSV/parquet")
    parser.add_argument("--recompute", action="store_true", help="强制从席位数据重算 F11 V3 与 F11 incremental")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    symbols = parse_symbols(args.symbols)
    if args.recompute or args.input_posi_file:
        positions = load_position_data(args.input_posi_file, symbols, args.start_date, args.end_date)
        factor = calculate_factor(positions, window=args.window)
        source = "recomputed from position data through F11 modules"
    else:
        component_detail = Path(args.component_detail)
        if component_detail.exists():
            factor = calculate_ensemble_from_components(
                load_component_detail(component_detail),
                window=args.window,
                symbols=symbols,
                start_date=args.start_date,
                end_date=args.end_date,
            )
            source = str(component_detail)
        else:
            factor = load_packaged_factor_sample(
                DEFAULT_OUTPUT,
                symbols=symbols,
                start_date=args.start_date,
                end_date=args.end_date,
            )
            source = "packaged factor sample"
    if factor.empty:
        raise RuntimeError("因子结果为空，请检查席位数据覆盖")
    output = Path(args.output)
    write_output(factor, output)
    summary: dict[str, Any] = {
        "factor_id": FACTOR_ID,
        "factor_name": FACTOR_NAME,
        "data_version": DATA_VERSION,
        "rows": int(len(factor)),
        "symbols": int(factor["symbol"].nunique()),
        "start": str(factor["date"].min()),
        "end": str(factor["date"].max()),
        "output": str(output),
        "symbol_universe": symbols,
        "source": source,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
