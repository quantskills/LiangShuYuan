"""
优先股数据层：登录、获取、处理、过滤、排序。
"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from rich.console import Console

console = Console()

# ── 依赖检查 ──────────────────────────────────────────────

MISSING = []
try:
    import panda_data  # noqa: F401
    from panda_data.readers.init_token import init_token
    from panda_data.readers import market_reference_reader as rr
except ImportError:
    MISSING.append("panda_data")

try:
    from rich.table import Table      # noqa: F401
    from rich.panel import Panel      # noqa: F401
    from rich import box              # noqa: F401
except ImportError:
    MISSING.append("rich")

if MISSING:
    print(f"缺少依赖包，请安装：pip install {' '.join(MISSING)}", file=sys.stderr)
    sys.exit(1)

# ── 常量 ──────────────────────────────────────────────────

# 发行规模分档（万元）
SCALE_BINS = [0, 100_000, 500_000, 1_000_000, 1_000_000_000]
SCALE_LABELS = ["<10亿", "10~50亿", "50~100亿", ">100亿"]

# 进度状态中文映射
PROGRESS_ORDER = ["方案实施", "股东大会通过", "证监会批准", "停止实施"]

# DDM 估值参数（可经环境变量覆盖）
DDM_REQUIRED_RETURN = float(os.environ.get("DDM_REQUIRED_RETURN", "0.06"))

# AT1 / 转股风险档位（实测 is_forced_conversion 与 is_convertible 同源，不单列强制转股档）
AT1_RISK_MED = "可转股"
AT1_RISK_LOW = "不可转股"
AT1_RISK_UNKNOWN = "未知"

# ── 登录 ──────────────────────────────────────────────────


def _env_path() -> Path:
    """返回 .env 路径：skill 根目录优先（安装位置），其次当前工作目录。"""
    skill_root = Path(__file__).resolve().parent.parent
    for cand in (skill_root / ".env", Path.cwd() / ".env"):
        if cand.exists():
            return cand
    return skill_root / ".env"  # 默认保存到 skill 根目录


def _load_env() -> dict[str, str]:
    """从 .env 文件读取账号密码。"""
    env_path = _env_path()
    if not env_path.exists():
        return {}
    result = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            result[k.strip()] = v.strip().strip('"').strip("'")
    return result


def _save_env(username: str, password: str):
    """保存账号密码到 .env（skill 根目录）。"""
    env_path = _env_path()
    content = (
        f'PANDA_DATA_USERNAME="{username}"\n'
        f'PANDA_DATA_PASSWORD="{password}"\n'
    )
    env_path.write_text(content, encoding="utf-8")
    console.print(f"[green]✅ 账号已保存到 {env_path}[/green]")


def pandata_login() -> str:
    """登录 PandaAI，返回 token。支持交互式首次配置。"""
    username = os.environ.get("PANDA_DATA_USERNAME")
    password = os.environ.get("PANDA_DATA_PASSWORD")

    if not username or not password:
        env = _load_env()
        username = username or env.get("PANDA_DATA_USERNAME")
        password = password or env.get("PANDA_DATA_PASSWORD")

    if not username or not password:
        console.print("\n[bold yellow]🔑 未检测到登录信息，请输入 PandaAI 账号：[/bold yellow]")
        try:
            username = input("  账号: ").strip()
            password = input("  密码: ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[red]取消登录[/red]")
            sys.exit(1)
        if not username or not password:
            console.print("[red]账号密码不能为空[/red]")
            sys.exit(1)

        save = input("  保存到 .env 文件？(y/n, 默认 y): ").strip().lower()
        if save != "n":
            _save_env(username, password)

    try:
        token = init_token(username=username, password=password)
        console.print("[dim]✅ 登录成功[/dim]")
        return token
    except Exception as e:
        console.print(f"[red]❌ 登录失败: {e}[/red]")
        sys.exit(1)


# ── 数据获取 ──────────────────────────────────────────────


@dataclass
class PreferredStockData:
    """全部优先股数据打包。"""
    detail: pd.DataFrame
    placement: pd.DataFrame
    rating: pd.DataFrame
    shares: pd.DataFrame
    trading: pd.DataFrame
    dividend: pd.DataFrame
    credit_rating: pd.DataFrame
    fetch_warnings: list[str] = field(default_factory=list)


def _extract_issuer(name: str) -> str:
    """从优先股名称提取发行主体简称。"""
    m = re.sub(r"优\d*$", "", name)
    return m if m else name


def _fetch_or_empty(api_func, warnings: list[str], api_name: str, **kwargs) -> pd.DataFrame:
    """调用 API，失败或返回空数据时记录告警（不再静默）。"""
    try:
        df = api_func(**kwargs)
        if df is not None and not df.empty:
            return df
        warnings.append(f"{api_name}: 返回空数据")
    except Exception as e:
        warnings.append(f"{api_name}: 调用失败 ({e})")
    return pd.DataFrame()


def fetch_all_data(token: str, date_range: tuple[str, str]) -> PreferredStockData:
    """获取全部 7 个接口的数据。失败接口记录到 fetch_warnings。"""
    start, end = date_range
    warnings: list[str] = []

    console.print("[dim]  获取优先股基本资料...[/dim]")
    try:
        detail = rr.get_stock_preferred_detail()
        if detail is None:
            warnings.append("get_stock_preferred_detail: 返回空数据")
            detail = pd.DataFrame()
    except Exception as e:
        warnings.append(f"get_stock_preferred_detail: 调用失败 ({e})")
        detail = pd.DataFrame()

    console.print("[dim]  获取配售/评级/股本/成交/分红/信用数据...[/dim]")
    placement = _fetch_or_empty(rr.get_stock_preferred_placement, warnings, "get_stock_preferred_placement")
    rating = _fetch_or_empty(rr.get_stock_preferred_rating, warnings, "get_stock_preferred_rating", start_date=start, end_date=end)
    shares = _fetch_or_empty(rr.get_stock_preferred_shares, warnings, "get_stock_preferred_shares", start_date=start, end_date=end)
    trading = _fetch_or_empty(rr.get_stock_preferred_trading, warnings, "get_stock_preferred_trading", start_date=start, end_date=end)
    dividend = _fetch_or_empty(rr.get_stock_preferred_dividend, warnings, "get_stock_preferred_dividend", start_date=start, end_date=end)
    credit_rating = _fetch_or_empty(rr.get_stock_issuer_credit_rating, warnings, "get_stock_issuer_credit_rating", start_date=start, end_date=end)

    return PreferredStockData(
        detail=detail, placement=placement, rating=rating,
        shares=shares, trading=trading, dividend=dividend,
        credit_rating=credit_rating, fetch_warnings=warnings,
    )


# ── 数据处理 ──────────────────────────────────────────────


def process_data(data: PreferredStockData) -> PreferredStockData:
    """数据增强处理：规模分档 + DDM 估值 + 累积/非累积 + AT1 转股稀释。"""
    d = data.detail.copy() if not data.detail.empty else pd.DataFrame()

    if not d.empty:
        d["issuer"] = d["name"].apply(_extract_issuer)

        # 发行规模分档：actual_issue_volume 单位是万股
        # 万股 × 面值100元/股 = 百万元 → ×100 得到万元
        issue_amount_万元 = pd.to_numeric(d["actual_issue_volume"], errors="coerce").fillna(0) * 100
        d["scale_bin"] = pd.cut(
            issue_amount_万元,
            bins=SCALE_BINS, labels=SCALE_LABELS, right=False,
        )

        d["is_issued"] = pd.to_numeric(d["actual_issue_volume"], errors="coerce").notna()

        # 条款字段规范化（API 可能返回 0/1 或 NaN）
        d["is_accumulated"] = pd.to_numeric(d.get("is_accumulated"), errors="coerce").fillna(0).astype(int) \
            if "is_accumulated" in d.columns else 0
        d["is_convertible"] = pd.to_numeric(d.get("is_convertible"), errors="coerce").fillna(0).astype(int) \
            if "is_convertible" in d.columns else 0
        d["is_forced_conversion"] = pd.to_numeric(d.get("is_forced_conversion"), errors="coerce").fillna(0).astype(int) \
            if "is_forced_conversion" in d.columns else 0
        d["forced_conversion_price"] = pd.to_numeric(d.get("forced_conversion_price"), errors="coerce") \
            if "forced_conversion_price" in d.columns else np.nan

        d = _compute_ddm_metrics(d, data.dividend)
        d = _compute_at1_risk(d)

    data.detail = d
    return data


# ── DDM 估值（股息贴现模型） ─────────────────────────────


def _compute_ddm_metrics(detail: pd.DataFrame, dividend: pd.DataFrame) -> pd.DataFrame:
    """为 detail 增加 DDM 指标列：

    - `div_per_share`  每股最近年度分红（元）＝分红总额(万元) / 股本(万股)
    - `ddm_yield`      DDM 实际股息率（%）＝ 每股分红 / 面值
    - `ddm_value`      内在价值（元）＝ 每股分红 / 要求回报率
    - `yield_diff`     DDM 股息率 − 票面股息率（百分点）

    优先股面值通常为 100 元；累计分红按最近一笔（dividend 表中最后一条）计算。
    无分红记录或股本缺失 → 对应指标为 NaN。
    """
    d = detail.copy()
    d["div_per_share"] = np.nan
    d["ddm_yield"] = np.nan
    d["ddm_value"] = np.nan
    d["yield_diff"] = np.nan

    if dividend is None or dividend.empty or d.empty:
        return d

    div = dividend.copy()
    if "symbol" not in div.columns or "total_dividend_amount" not in div.columns:
        return d

    # 每股分红（元）＝ 分红总额(万元) / 股本(万股)，两个"万"相消
    div = div.copy()
    div["div_per_share_raw"] = pd.to_numeric(div["total_dividend_amount"], errors="coerce")
    # 按除权日排序后取最新一笔：先丢弃无日期记录（NaN 日期可能对应旧/重复数据，
    # 且 na_position=last 会让 .last() 误取到它们），再按日期升序取末行
    if "dividend_date" in div.columns:
        div = div[div["dividend_date"].notna()]
        div = div.sort_values("dividend_date")
    else:
        div = div.sort_values("div_per_share_raw", na_position="last")
    div_agg = div.groupby("symbol")["div_per_share_raw"].last()

    shares = pd.to_numeric(d["actual_issue_volume"], errors="coerce")
    if "face_value" in d.columns:
        face = pd.to_numeric(d["face_value"], errors="coerce").fillna(100)
    else:
        face = pd.Series(100.0, index=d.index)

    d["div_per_share"] = d["symbol"].map(div_agg) / shares
    valid_div = d["div_per_share"].notna() & (d["div_per_share"] > 0) & (d["div_per_share"].replace([np.inf, -np.inf], np.nan).notna())

    d.loc[valid_div, "ddm_yield"] = (d.loc[valid_div, "div_per_share"] / face[valid_div] * 100)
    d.loc[valid_div, "ddm_value"] = d.loc[valid_div, "div_per_share"] / DDM_REQUIRED_RETURN

    if "dividend_yield" in d.columns:
        ticket_yield = pd.to_numeric(d["dividend_yield"], errors="coerce")
        d.loc[valid_div & ticket_yield.notna(), "yield_diff"] = (
            d.loc[valid_div & ticket_yield.notna(), "ddm_yield"]
            - ticket_yield[valid_div & ticket_yield.notna()]
        )
    return d


# ── 累积 / 非累积股息 ─────────────────────────────────────


def classify_accumulation(detail: pd.DataFrame) -> pd.Series:
    """返回每只优先股的累积属性标签。

    - `is_accumulated=1` → "累积"（拖欠股息需补付，分红预测需谨慎）
    - `is_accumulated=0` → "非累积"
    - 字段缺失 → "未知"
    """
    if "is_accumulated" not in detail.columns:
        return pd.Series(["未知"] * len(detail), index=detail.index)
    return detail["is_accumulated"].map({1: "累积", 0: "非累积"}).fillna("未知")


# ── AT1 / 转股稀释逻辑 ────────────────────────────────────


def _compute_at1_risk(detail: pd.DataFrame) -> pd.DataFrame:
    """为 detail 增加 AT1 / 转股相关列：

    - `at1_risk`            风险档位：可转股 / 不可转股 / 未知
    - `conversion_shares`   潜在转股股数（万股）＝ 优先股股本(万股) × 面值 / 转股价
    - `conversion_note`     说明文案

    注：实测数据源 `is_forced_conversion` 与 `is_convertible` 完全一致（无独立信息），
    故不区分"强制转股"档位，风险按"可转股"统一标注。
    """
    d = detail.copy()
    d["at1_risk"] = AT1_RISK_UNKNOWN
    d["conversion_shares"] = np.nan
    d["conversion_note"] = ""

    if "is_convertible" not in d.columns:
        return d

    convertible = d["is_convertible"].eq(1)

    d.loc[~convertible, "at1_risk"] = AT1_RISK_LOW
    d.loc[convertible, "at1_risk"] = AT1_RISK_MED

    # 潜在转股股数（万股）＝ 股本(万股) × 面值 / 转股价(元/股)
    conv_mask = convertible & d["forced_conversion_price"].notna() & (d["forced_conversion_price"] > 0)
    shares = pd.to_numeric(d["actual_issue_volume"], errors="coerce")
    if "face_value" in d.columns:
        face = pd.to_numeric(d["face_value"], errors="coerce").fillna(100)
    else:
        face = pd.Series(100.0, index=d.index)
    if conv_mask.any():
        d.loc[conv_mask, "conversion_shares"] = (
            shares[conv_mask] * face[conv_mask] / d.loc[conv_mask, "forced_conversion_price"]
        )
        notes = []
        for idx in d.loc[conv_mask].index:
            price = d.loc[idx, "forced_conversion_price"]
            sh = d.loc[idx, "conversion_shares"]
            notes.append(f"可转股，按转股价 {price:.2f} 元/股折算约 {sh:.1f} 万股潜在普通股")
        d.loc[conv_mask, "conversion_note"] = notes

    # 可转股但缺转股价 → 标注但不计算
    missing_price = convertible & d["forced_conversion_price"].isna()
    if missing_price.any():
        d.loc[missing_price, "conversion_note"] = "可转股，但缺少转股价数据"
    return d


# ── 过滤 ──────────────────────────────────────────────────


def apply_filters(data: PreferredStockData, args) -> tuple[PreferredStockData, str]:
    """根据 CLI 参数过滤数据。"""
    desc_parts = []
    df = data.detail.copy() if not data.detail.empty else pd.DataFrame()

    if df.empty:
        return data, ""

    if args.symbol:
        df = df[df["symbol"] == args.symbol]
        desc_parts.append(f"symbol={args.symbol}")

    if args.search:
        df = df[df["name"].str.contains(args.search, na=False, case=False)]
        desc_parts.append(f"搜索「{args.search}」")

    if args.issuer:
        df = df[df["issuer"].str.contains(args.issuer, na=False, case=False)]
        desc_parts.append(f"主体「{args.issuer}」")

    if args.dividend:
        div_symbols = set(data.dividend["symbol"].unique()) if not data.dividend.empty else set()
        df = df[df["symbol"].isin(div_symbols)]
        desc_parts.append("有分红")

    if args.active:
        trade_symbols = set(data.trading["symbol"].unique()) if not data.trading.empty else set()
        df = df[df["symbol"].isin(trade_symbols)]
        desc_parts.append("有成交")

    data.detail = df
    # 同步过滤 trading 和 dividend，只保留 detail 中存在的 symbol
    filtered_symbols = set(df["symbol"])
    if not data.trading.empty:
        data.trading = data.trading[data.trading["symbol"].isin(filtered_symbols)]
    if not data.dividend.empty:
        data.dividend = data.dividend[data.dividend["symbol"].isin(filtered_symbols)]
    return data, " ".join(desc_parts)


# ── 排序 ──────────────────────────────────────────────────


def sort_data(data: PreferredStockData, sort_by: Optional[str]) -> PreferredStockData:
    """按指定字段排序。"""
    df = data.detail
    if df.empty or not sort_by:
        return data

    sort_map = {
        "yield": ("dividend_yield", False),
        "ddm_yield": ("ddm_yield", False),
        "volume": ("actual_issue_volume", False),
        "amount": ("actual_raising_amount", False),
    }
    if sort_by in sort_map:
        col, ascending = sort_map[sort_by]
        if col in df.columns:
            df = df.sort_values(col, ascending=ascending)
    data.detail = df
    return data
