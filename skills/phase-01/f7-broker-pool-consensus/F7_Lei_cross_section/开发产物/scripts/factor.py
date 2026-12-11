import argparse
import inspect
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import panda_data


DEFAULT_TARGET_SYMBOLS = [
    "A", "B", "C", "CS", "EB", "EG", "FB", "I", "J", "JD", "JM", "L", "LH",
    "M", "P", "PG", "PP", "RR", "V", "Y", "AG", "AL", "AO", "AU", "BR",
    "BU", "CU", "FU", "HC", "NI", "PB", "RB", "RU", "SN", "SP", "SS", "WR",
    "ZN", "AP", "CF", "CJ", "CY", "FG", "JR", "LR", "MA", "OI", "PF", "PK",
    "PM", "PX", "RI", "RM", "RS", "SA", "SF", "SH", "SM", "SR", "TA", "UR",
    "WH", "ZC", "BC", "EC", "LU", "NR", "SC", "LC", "SI", "IC", "IF", "IH",
    "IM", "T", "TF", "TL", "TS",
]
DEFAULT_HORIZONS = [1, 5, 10]
DATA_VERSION = "pandaai_scientific_broker_pool_consensus_v3_no_lookahead_lagged"


def safe_api_call(func, *args, **kwargs):
    retry = 0
    max_retry = 10
    while True:
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            msg = str(exc)
            if "500010" in msg:
                print("\n[PandaAI] hit rate limit, wait 60 seconds then retry...\n")
                time.sleep(60)
            elif "timed out" in msg.lower():
                retry += 1
                if retry > max_retry:
                    raise
                wait = min(30, retry * 5)
                print(f"\n[PandaAI] request timed out, retry after {wait}s ({retry}/{max_retry})\n")
                time.sleep(wait)
            else:
                raise


def month_ranges(start_date: str, end_date: str):
    start = datetime.strptime(start_date, "%Y%m%d")
    end = datetime.strptime(end_date, "%Y%m%d")
    current = start
    while current <= end:
        if current.month == 12:
            month_end = current.replace(year=current.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            month_end = current.replace(month=current.month + 1, day=1) - timedelta(days=1)
        month_end = min(month_end, end)
        yield current.strftime("%Y%m%d"), month_end.strftime("%Y%m%d")
        current = month_end + timedelta(days=1)


def extract_underlying(symbol):
    match = re.match(r"([A-Z]+)", str(symbol).upper())
    return match.group(1) if match else np.nan


def extract_contract(symbol):
    match = re.search(r"([A-Z]+\d{4})", str(symbol).upper())
    return match.group(1) if match else np.nan


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)


def find_project_root(start_path=None):
    current = Path(start_path or __file__).resolve()
    for path in [current] + list(current.parents):
        if (path / "03_F7项目").exists() or (path / "99_历史备份").exists():
            return path
    return current.parents[4] if len(current.parents) > 4 else current.parent


def read_legacy_credentials(project_root):
    candidates = [
        project_root / "03_F7项目/time_series/开发产物/scripts/factor_base_f7.py",
        project_root / "99_历史备份/_backup_before_scientific_update_20260615_145243/cross_factor.py",
    ]
    for path in candidates:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        username_match = re.search(r'username\s*=\s*username\s+or\s+["\']([^"\']+)["\']', text)
        password_match = re.search(r'password\s*=\s*password\s+or\s+["\']([^"\']+)["\']', text)
        if username_match and password_match:
            return username_match.group(1), password_match.group(1)
    return None, None


def resolve_credentials(username=None, password=None):
    username = username or os.getenv("PANDAAI_USERNAME")
    password = password or os.getenv("PANDAAI_PASSWORD")
    base_url = os.getenv("PANDAAI_BASE_URL")

    if username and password:
        return username, password, base_url

    legacy_username, legacy_password = read_legacy_credentials(find_project_root())
    username = username or legacy_username
    password = password or legacy_password
    return username, password, base_url


def init_pandaai(username=None, password=None):
    username, password, base_url = resolve_credentials(username, password)
    if not username or not password:
        raise ValueError(
            "Missing PandaAI credentials. Pass --username/--password or set "
            "PANDAAI_USERNAME/PANDAAI_PASSWORD."
        )

    kwargs = {"username": username, "password": password}
    if base_url and "base_url" in inspect.signature(panda_data.init_token).parameters:
        kwargs["base_url"] = base_url
    panda_data.init_token(**kwargs)


def download_dominant_quotes(target_symbols, quote_start, quote_end, sleep_seconds=3.0):
    frames = []
    ranges = list(month_ranges(quote_start, quote_end))
    total_tasks = len(target_symbols) * len(ranges)
    counter = 0
    for sym in target_symbols:
        for start, end in ranges:
            counter += 1
            print(f"[Quotes] {counter}/{total_tasks} {sym} {start}~{end}")
            tmp = safe_api_call(
                panda_data.get_future_daily_post,
                symbol=[f"{sym}_DOMINANT"],
                start_date=start,
                end_date=end,
            )
            if tmp is not None and len(tmp) > 0:
                frames.append(tmp)
            time.sleep(sleep_seconds)
    if not frames:
        raise ValueError("No quote data downloaded.")
    result = pd.concat(frames, ignore_index=True).drop_duplicates()
    print(f"\nQuote data downloaded: {len(result):,} rows\n")
    return result


def build_dominant_map(quote_df, target_symbols):
    required = ["date", "dominant_id", "underlying_symbol", "exchange", "close"]
    missing = [col for col in required if col not in quote_df.columns]
    if missing:
        raise ValueError(f"Quote data missing columns: {missing}")
    quote_df = quote_df.copy()
    quote_df["date"] = quote_df["date"].astype(str).str.replace("-", "", regex=False)
    quote_df["underlying"] = quote_df["underlying_symbol"].astype(str).str.upper()
    quote_df["dominant_contract"] = quote_df["dominant_id"].astype(str).str.upper().apply(extract_contract)
    quote_df = quote_df[quote_df["underlying"].isin(target_symbols)].copy()
    dominant_map = quote_df[["underlying", "date", "dominant_contract", "exchange"]].drop_duplicates()
    dominant_map = dominant_map.dropna(subset=["dominant_contract"])
    if dominant_map.empty:
        raise ValueError("Dominant contract map is empty.")
    return quote_df, dominant_map


def build_future_returns(quote_df, horizons, signal_lag_days=1):
    """Build forward returns starting after the signal is tradeable.

    Position rankings are usually available after the trading session. With the
    default one-day lag, a factor formed on date t is traded on the next quoted
    date, and ret_1d measures next-trade-date close to the following close.
    """
    quote_df = quote_df.copy()
    quote_df["close"] = pd.to_numeric(quote_df["close"], errors="coerce")
    quote_df = quote_df.dropna(subset=["close"]).sort_values(["underlying", "date"])
    grouped = quote_df.groupby("underlying")
    quote_df["execution_date"] = grouped["date"].shift(-signal_lag_days)
    quote_df["execution_close"] = grouped["close"].shift(-signal_lag_days)
    for horizon in horizons:
        future_close = grouped["close"].shift(-(signal_lag_days + horizon))
        quote_df[f"ret_{horizon}d"] = future_close / quote_df["execution_close"] - 1
    cols = ["underlying", "date", "close", "execution_date", "execution_close"]
    return quote_df[cols + [f"ret_{h}d" for h in horizons]]


def download_position_data(position_start, position_end, rank_max=20, sleep_seconds=3.0):
    frames = []
    ranges = list(month_ranges(position_start, position_end))
    for i, (start, end) in enumerate(ranges, start=1):
        print(f"[Position] {i}/{len(ranges)} {start}~{end}")
        tmp = safe_api_call(
            panda_data.get_future_symbol_posi,
            start_date=start,
            end_date=end,
            rank_max=rank_max,
        )
        if tmp is not None and len(tmp) > 0:
            frames.append(tmp)
        time.sleep(sleep_seconds)
    if not frames:
        raise ValueError("No position data downloaded.")
    result = pd.concat(frames, ignore_index=True).drop_duplicates()
    print(f"\nPosition data downloaded: {len(result):,} rows\n")
    return result


def clean_position_data(posi_df, target_symbols):
    required = ["date", "symbol", "broker_name", "position_type", "change_oi", "open_interest", "rank_num"]
    missing = [col for col in required if col not in posi_df.columns]
    if missing:
        raise ValueError(f"Position data missing columns: {missing}")
    posi_df = posi_df.copy()
    posi_df["date"] = posi_df["date"].astype(str).str.replace("-", "", regex=False)
    posi_df["symbol"] = posi_df["symbol"].astype(str).str.upper()
    posi_df["broker_name"] = posi_df["broker_name"].astype(str).str.strip()
    posi_df["position_type"] = posi_df["position_type"].astype(str).str.lower()
    posi_df["underlying"] = posi_df["symbol"].apply(extract_underlying)
    posi_df["contract"] = posi_df["symbol"].apply(extract_contract)
    for col in ["change_oi", "open_interest", "rank_num"]:
        posi_df[col] = pd.to_numeric(posi_df[col], errors="coerce")
    posi_df = posi_df[posi_df["underlying"].isin(target_symbols)]
    posi_df = posi_df[posi_df["position_type"].isin(["long", "short"])]
    posi_df = posi_df.dropna(
        subset=["date", "underlying", "contract", "broker_name", "change_oi", "open_interest", "rank_num"]
    )
    return posi_df[posi_df["open_interest"] > 0].copy()


def _select_from_history(history, min_share, top_n, min_days, by_underlying):
    total = (
        history.groupby(["underlying", "broker_name"])["open_interest"]
        .sum()
        .rename("broker_open_interest")
        .reset_index()
    )
    denom = (
        history.groupby("underlying")["open_interest"]
        .sum()
        .rename("total_open_interest")
        .reset_index()
    )
    days = (
        history.groupby(["underlying", "broker_name"])["date"]
        .nunique()
        .rename("active_days")
        .reset_index()
    )
    stats = total.merge(denom, on="underlying", how="left").merge(days, on=["underlying", "broker_name"], how="left")
    stats["participation_share"] = stats["broker_open_interest"] / stats["total_open_interest"]
    stats = stats[stats["active_days"] >= min_days].copy()
    stats = stats.sort_values(["underlying", "participation_share", "active_days"], ascending=[True, False, False])

    if by_underlying:
        selected = (
            stats[stats["participation_share"] >= min_share]
            .groupby("underlying", group_keys=False)
            .head(top_n)
            .copy()
        )
    else:
        global_stats = (
            history.groupby("broker_name")
            .agg(broker_open_interest=("open_interest", "sum"), active_days=("date", "nunique"))
            .reset_index()
        )
        total_oi = global_stats["broker_open_interest"].sum()
        global_stats["participation_share"] = global_stats["broker_open_interest"] / total_oi
        selected_names = (
            global_stats[(global_stats["participation_share"] >= min_share) & (global_stats["active_days"] >= min_days)]
            .sort_values(["participation_share", "active_days"], ascending=False)
            .head(top_n)["broker_name"]
            .tolist()
        )
        selected = stats[stats["broker_name"].isin(selected_names)].copy()

    return selected


def select_historical_broker_pool(
    main_posi_df,
    min_share=0.01,
    top_n=12,
    min_days=10,
    by_underlying=True,
    lookback_days=60,
):
    """Select broker pools per factor date using only earlier dates."""
    data = main_posi_df.copy()
    data["date"] = data["date"].astype(str)
    data["date_dt"] = pd.to_datetime(data["date"], format="%Y%m%d", errors="coerce")
    data = data.dropna(subset=["date_dt"]).sort_values("date_dt")

    selected_frames = []
    for current_date, date_data in data.groupby("date", sort=True):
        current_dt = date_data["date_dt"].iloc[0]
        history = data[data["date_dt"] < current_dt]
        if lookback_days and lookback_days > 0:
            start_dt = current_dt - pd.Timedelta(days=lookback_days)
            history = history[history["date_dt"] >= start_dt]
        if history.empty:
            continue
        selected = _select_from_history(history, min_share, top_n, min_days, by_underlying)
        if selected.empty:
            continue
        selected["date"] = current_date
        selected["selection_end_date"] = history["date"].max()
        selected["lookback_days"] = lookback_days
        selected_frames.append(selected)

    if not selected_frames:
        raise ValueError(
            "Historical broker pool is empty. Lower --broker-min-share/--broker-min-days "
            "or increase --broker-lookback-days."
        )

    return pd.concat(selected_frames, ignore_index=True)


def calc_scientific_consensus(group, broker_pool, min_active_brokers=4):
    if isinstance(group.name, tuple):
        underlying, date = group.name[0], group.name[1]
    else:
        underlying = group["underlying"].iloc[0]
        date = group["date"].iloc[0]

    selected_rows = broker_pool[
        broker_pool["underlying"].eq(underlying) & broker_pool["date"].astype(str).eq(str(date))
    ]
    selected = selected_rows["broker_name"].unique().tolist()
    core = group[group["broker_name"].isin(selected)].copy()
    method = "historical_oi_share_by_underlying"
    if core.empty:
        return pd.Series({
            "factor_value": np.nan,
            "consensus_ratio": np.nan,
            "consensus_direction": 0,
            "active_core_brokers": 0,
            "bullish_core_brokers": 0,
            "bearish_core_brokers": 0,
            "core_broker_list": "",
            "broker_selection_method": method,
            "selected_broker_count": 0,
        })

    core["directional_change"] = np.where(core["position_type"].eq("short"), -core["change_oi"], core["change_oi"])
    broker_signal = (
        core.groupby("broker_name")
        .agg(directional_change=("directional_change", "sum"), open_interest=("open_interest", "sum"))
        .reset_index()
    )
    broker_signal["direction"] = np.sign(broker_signal["directional_change"]).replace(0, np.nan)
    broker_signal = broker_signal.dropna(subset=["direction"])
    active = int(len(broker_signal))
    bullish_weight = float(broker_signal.loc[broker_signal["direction"] > 0, "open_interest"].sum())
    bearish_weight = float(broker_signal.loc[broker_signal["direction"] < 0, "open_interest"].sum())
    total_weight = bullish_weight + bearish_weight
    bullish = int((broker_signal["direction"] > 0).sum())
    bearish = int((broker_signal["direction"] < 0).sum())

    if active < min_active_brokers or total_weight <= 0:
        return pd.Series({
            "factor_value": np.nan,
            "consensus_ratio": np.nan,
            "consensus_direction": 0,
            "active_core_brokers": active,
            "bullish_core_brokers": bullish,
            "bearish_core_brokers": bearish,
            "core_broker_list": ",".join(broker_signal["broker_name"].astype(str).tolist()),
            "broker_selection_method": method,
            "selected_broker_count": int(len(selected)),
        })

    if bullish_weight >= bearish_weight:
        direction = 1
        ratio = bullish_weight / total_weight
    else:
        direction = -1
        ratio = bearish_weight / total_weight

    breadth = max(bullish, bearish) / active
    factor_value = direction * ratio * breadth
    return pd.Series({
        "factor_value": factor_value,
        "consensus_ratio": ratio,
        "consensus_direction": direction,
        "active_core_brokers": active,
        "bullish_core_brokers": bullish,
        "bearish_core_brokers": bearish,
        "core_broker_list": ",".join(broker_signal["broker_name"].astype(str).tolist()),
        "broker_selection_method": method,
        "selected_broker_count": int(len(selected)),
    })


def score_from_factor(series):
    return (50 + 50 * series).clip(0, 100)


def make_signal(row, threshold):
    if pd.isna(row.get("consensus_ratio")) or row.get("consensus_ratio", 0) < threshold:
        return 0
    return int(row.get("consensus_direction", 0))


def build_factor_panel(main_posi_df, broker_pool, consensus_threshold, min_active_brokers):
    factor_df = (
        main_posi_df.groupby(["underlying", "date", "dominant_contract", "exchange"], group_keys=False)
        .apply(lambda g: calc_scientific_consensus(g, broker_pool, min_active_brokers=min_active_brokers))
        .reset_index()
        .dropna(subset=["factor_value"])
    )
    factor_df["signal_date"] = factor_df["date"]
    factor_df["symbol"] = factor_df["dominant_contract"]
    factor_df["factor_id"] = "F7"
    factor_df["factor_name"] = "Scientific Broker Pool Consensus Follow Factor"
    factor_df["asset_type"] = "future"
    factor_df["score"] = score_from_factor(factor_df["factor_value"])
    factor_df["rank"] = factor_df.groupby("date")["factor_value"].rank(ascending=False, method="first").astype(int)
    factor_df["signal"] = factor_df.apply(lambda row: make_signal(row, consensus_threshold), axis=1)
    factor_df["consensus_threshold"] = consensus_threshold
    factor_df["core_brokers"] = "historical_dynamic_by_underlying_oi_share"
    factor_df["data_version"] = DATA_VERSION
    factor_df["update_time"] = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    return factor_df


def load_target_symbols(args):
    if args.symbols_file:
        symbol_df = pd.read_csv(args.symbols_file)
        if "symbol" not in symbol_df.columns:
            raise ValueError("--symbols-file must contain a symbol column.")
        symbols = symbol_df["symbol"].dropna().astype(str).str.upper().str.strip().tolist()
    else:
        symbols = [x.strip().upper() for x in args.symbols.split(",") if x.strip()]
    return list(dict.fromkeys(symbols))


def run_factor_pipeline(args):
    target_symbols = load_target_symbols(args)
    horizons = [int(x.strip()) for x in args.horizons.split(",") if x.strip()]
    init_pandaai(args.username, args.password)

    quote_df = download_dominant_quotes(target_symbols, args.quote_start, args.quote_end)
    quote_df, dominant_map = build_dominant_map(quote_df, target_symbols)
    quote_ret_df = build_future_returns(quote_df, horizons, signal_lag_days=args.signal_lag_days)

    posi_df = download_position_data(args.position_start, args.position_end, args.rank_max)
    posi_df = clean_position_data(posi_df, target_symbols)
    main_posi_df = posi_df.merge(
        dominant_map,
        left_on=["underlying", "date", "contract"],
        right_on=["underlying", "date", "dominant_contract"],
        how="inner",
    )
    if main_posi_df.empty:
        raise ValueError("Main contract position data is empty after matching.")

    broker_pool = select_historical_broker_pool(
        main_posi_df,
        min_share=args.broker_min_share,
        top_n=args.broker_top_n,
        min_days=args.broker_min_days,
        by_underlying=not args.global_broker_pool,
        lookback_days=args.broker_lookback_days,
    )
    factor_df = build_factor_panel(
        main_posi_df,
        broker_pool=broker_pool,
        consensus_threshold=args.consensus_threshold,
        min_active_brokers=args.min_active_core_brokers,
    )
    merged_df = factor_df.merge(quote_ret_df, on=["underlying", "date"], how="inner")
    merged_df["trade_date"] = merged_df["execution_date"]
    factor_df = factor_df.merge(
        quote_ret_df[["underlying", "date", "execution_date"]],
        on=["underlying", "date"],
        how="left",
    )
    factor_df["trade_date"] = factor_df["execution_date"]
    merged_df = merged_df.dropna(subset=["factor_value", "trade_date"] + [f"ret_{h}d" for h in horizons])
    factor_df = factor_df.dropna(subset=["trade_date"])

    ensure_dir(args.output_dir)
    production_cols = [
        "trade_date", "signal_date", "asset_type", "symbol", "underlying", "exchange", "factor_id", "factor_name",
        "factor_value", "consensus_ratio", "consensus_direction", "active_core_brokers",
        "bullish_core_brokers", "bearish_core_brokers", "core_broker_list", "selected_broker_count",
        "broker_selection_method", "score", "rank", "signal", "consensus_threshold", "core_brokers",
        "data_version", "update_time",
    ]
    factor_df[production_cols].to_parquet(os.path.join(args.output_dir, "数据库.parquet"), index=False)
    factor_df[production_cols].to_csv(os.path.join(args.output_dir, "factor_result.csv"), index=False, encoding="utf-8-sig")
    merged_df.to_csv(os.path.join(args.output_dir, "main_factor_panel.csv"), index=False, encoding="utf-8-sig")
    dominant_map.to_csv(os.path.join(args.output_dir, "dominant_contract_map.csv"), index=False, encoding="utf-8-sig")
    broker_pool.to_csv(os.path.join(args.output_dir, "historical_broker_pool.csv"), index=False, encoding="utf-8-sig")
    return factor_df, merged_df


def parse_args():
    parser = argparse.ArgumentParser(description="F7 Scientific Broker Pool Consensus Factor")
    parser.add_argument("--symbols", default=",".join(DEFAULT_TARGET_SYMBOLS))
    parser.add_argument("--symbols-file", default=None)
    parser.add_argument("--position-start", default="20250101")
    parser.add_argument("--position-end", default="20250331")
    parser.add_argument("--quote-start", default="20250101")
    parser.add_argument("--quote-end", default="20250430")
    parser.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    parser.add_argument("--rank-max", type=int, default=20)
    parser.add_argument("--signal-lag-days", type=int, default=1)
    parser.add_argument("--consensus-threshold", type=float, default=0.60)
    parser.add_argument("--min-active-core-brokers", type=int, default=4)
    parser.add_argument("--broker-min-share", type=float, default=0.01)
    parser.add_argument("--broker-top-n", type=int, default=12)
    parser.add_argument("--broker-min-days", type=int, default=10)
    parser.add_argument("--broker-lookback-days", type=int, default=60)
    parser.add_argument("--global-broker-pool", action="store_true")
    parser.add_argument("--output-dir", default="outputs_scientific_broker_pool_v3")
    parser.add_argument("--username", default=None)
    parser.add_argument("--password", default=None)
    return parser.parse_args()


if __name__ == "__main__":
    factor, panel = run_factor_pipeline(parse_args())
    print(f"factor rows: {len(factor)}")
    print(f"panel rows: {len(panel)}")
