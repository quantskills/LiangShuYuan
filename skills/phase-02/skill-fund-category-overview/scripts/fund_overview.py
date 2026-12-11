#!/usr/bin/env python3
"""
fund-overview — 全品类基金分类总览

一键输出全市场基金的四维报告 + HTML 图表。
首次使用会交互式询问账号密码并保存到 .env 文件。
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

import pandas as pd

# ── 依赖检查 ──────────────────────────────────────────────

MISSING = []

try:
    import panda_data
    from panda_data.client import get_client
except ImportError:
    MISSING.append("panda_data")

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich import box
except ImportError:
    MISSING.append("rich")

if MISSING:
    print(f"缺少依赖包，请安装：pip install {' '.join(MISSING)}", file=sys.stderr)
    sys.exit(1)

console = Console()

# ── 域类型 ─────────────────────────────────────────────────


class FundStatus(Enum):
    LIVE = "L"
    DELISTED = "D"
    INACTIVE = "I"

    @property
    def label(self) -> str:
        return {"L": "运作中", "D": "已终止/清盘", "I": "暂停/未成立"}[self.value]


def _status_label(code: str) -> str:
    try:
        return FundStatus(code).label
    except ValueError:
        return "未知"


class FundSubType(Enum):
    ETF = "ETF"
    LOF = "LOF"
    FOF = "FOF"


# ── 常量 ──────────────────────────────────────────────────

FEE_BINS = [0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.01, 100]
FEE_LABELS = [
    "极低 (<0.25%)", "低 (0.25~0.5%)", "中等偏低 (0.5~0.75%)",
    "中等 (0.75~1.0%)", "高 (1.0~1.5%)", "很高 (1.5~2.0%)", "极高 (>2.0%)",
]

REPORT_SECTIONS = [
    {"id": "cross",      "icon": "📊", "title": "分类总览"},
    {"id": "size_dist",  "icon": "📈", "title": "规模分布"},
    {"id": "fee_dist",   "icon": "💰", "title": "费率分布（管理费+托管费）"},
    {"id": "status_dist","icon": "🚩", "title": "状态分布"},
]

# ── 数据容器 ────────────────────────────────────────────────


@dataclass
class ReportData:
    df: pd.DataFrame
    cross: pd.DataFrame
    size_dist: pd.DataFrame
    fee_dist: pd.DataFrame
    status_dist: pd.DataFrame
    filter_desc: str = ""

    @property
    def fund_count(self) -> int:
        return len(self.df)

    def get_section_df(self, section_id: str) -> pd.DataFrame:
        return {
            "cross": self.cross, "size_dist": self.size_dist,
            "fee_dist": self.fee_dist, "status_dist": self.status_dist,
        }[section_id]


def _build_distribution(series, label_col, reindex_map=None):
    dist = series.value_counts()
    if reindex_map:
        dist = dist.reindex(reindex_map, fill_value=0)
    total = dist.sum()
    return pd.DataFrame({
        label_col: dist.index, "基金数量": dist.values,
        "占比(%)": (dist.values / total * 100).round(2),
    })


# ── 登录 ──────────────────────────────────────────────────


def _env_path() -> Path:
    """返回 .env 文件路径：skill 根目录优先（安装位置），其次当前工作目录。

    这样无论从哪个目录（包括 agent 工作区）运行都能找到登录凭证。
    """
    skill_root = Path(__file__).resolve().parent.parent
    for cand in (skill_root / ".env", Path.cwd() / ".env"):
        if cand.exists():
            return cand
    return skill_root / ".env"  # 默认保存到 skill 根目录


def _load_env():
    """从 .env 文件加载环境变量（如果存在）。值自动去除首尾引号。"""
    env_file = _env_path()
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                os.environ.setdefault(k.strip(), v)


def _save_env(username: str, password: str):
    """保存账号密码到 .env 文件。"""
    env_file = _env_path()
    existing = {}
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                existing[k.strip()] = v.strip()
    existing["PANDA_DATA_USERNAME"] = username
    existing["PANDA_DATA_PASSWORD"] = password
    lines = [f"{k}={v}" for k, v in existing.items()]
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    console.print(f"[green]✅ 账号已保存到 {env_file}[/green]")


def _interactive_login() -> tuple[str, str]:
    """交互式询问账号密码。"""
    console.print("\n[yellow]🔑 未检测到登录信息，请输入 PandaAI 账号：[/yellow]")
    username = input("  账号: ").strip()
    password = input("  密码: ").strip()
    if not username or not password:
        console.print("[red]账号和密码不能为空[/red]")
        sys.exit(1)
    save = input("  保存到 .env 文件？(y/n, 默认 y): ").strip().lower()
    if save != "n":
        _save_env(username, password)
    return username, password


def pandata_login() -> str:
    """登录 PandaAI，返回 token。"""
    _load_env()
    username = os.environ.get("PANDA_DATA_USERNAME")
    password = os.environ.get("PANDA_DATA_PASSWORD")
    base_url = os.environ.get("PANDA_DATA_BASE_URL", "http://pandadata.pandaaiquant.com")

    if not username or not password:
        username, password = _interactive_login()

    return panda_data.init_token(
        username=username, password=password, base_url=base_url,
    )


# ── 数据获取 ──────────────────────────────────────────────


def fetch_all_funds(token: str) -> pd.DataFrame:
    client = get_client()
    df = client.fetch_dataframe(
        endpoint="/fund/getAllFunds", payload={"token": token},
    )
    if df.empty:
        console.print("[red]错误: 未获取到基金数据[/red]")
        sys.exit(1)
    return df


# ── 数据处理 ──────────────────────────────────────────────


def process_funds(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["total_fee"] = d["m_fee"].fillna(0) + d["c_fee"].fillna(0)
    d["fee_bin"] = pd.cut(d["total_fee"], bins=FEE_BINS, labels=FEE_LABELS, right=False)
    d["status_cn"] = d["status"].apply(_status_label)
    for st in FundSubType:
        d[st.name.lower()] = d["name"].str.contains(st.value, na=False, regex=False)
    return d


def build_cross_table(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for ft in sorted(df["fund_type"].dropna().unique()):
        subset = df[df["fund_type"] == ft]
        rows.append({
            "基金类型": ft, "总数": len(subset),
            **{st.name: subset[st.name.lower()].sum() for st in FundSubType},
        })
    return pd.DataFrame(rows)


# ── 规模计算（规格：规模 = 份额 × 单位净值） ──────────────────

# 净资产数值的候选列（按优先级）。单位可能是"元"或"亿元"，_normalize_to_yi 自动归一。
NET_ASSET_COLS = ["net_asset", "total_netasset", "net_assets"]


def _normalize_to_yi(series: pd.Series) -> pd.Series:
    """将净资产数值归一化为"亿元"。

    自动判断单位：若数值量级明显是"元"（中位数 > 1e8），除以 1e8；
    否则视为已是亿元原样返回。无法判断时返回原值。
    """
    s = pd.to_numeric(series, errors="coerce")
    valid = s.dropna()
    if valid.empty:
        return s
    median = valid.median()
    if median > 1e8:  # 元 → 亿元
        return s / 1e8
    return s


def compute_fund_scale(df: pd.DataFrame) -> pd.Series:
    """计算每只基金的规模（亿元），口径：规模 = 份额 × 单位净值。

    数据可得性策略（按优先级）：
      1. `net_asset` / `total_netasset` / `net_assets`：净资产字段，直接表示规模；
      2. 若仅有所持份额与净值字段（如 `issue_amount` × `unit_nav`），用"份额 × 净值"相乘；
      3. 回退：`issue_amount` × `p_value`（发行份额 × 面值，**发行规模近似口径**，
         仅反映成立时规模，与真实净资产有偏差，报告中须标注）；
      4. 均不可用 → NaN（报告标注规模不可用）。

    份额字段可能是字符串，先做数值化；乘完再归一为亿元。
    """
    d = df.copy()

    # 1) 净资产字段优先
    for col in NET_ASSET_COLS:
        if col in d.columns:
            s = _normalize_to_yi(d[col])
            if s.notna().any():
                return s

    # 2) 份额 × 单位净值
    share_col = None
    for col in ("shares", "total_shares", "fund_units", "issue_amount", "units"):
        if col in d.columns:
            share_col = col
            break
    nav_col = None
    for col in ("unit_nav", "nav"):
        if col in d.columns:
            nav_col = col
            break
    if share_col and nav_col:
        shares = pd.to_numeric(d[share_col], errors="coerce")
        nav = pd.to_numeric(d[nav_col], errors="coerce")
        scale = shares * nav
        # shares 若是"亿份"量级（数值偏小），乘净值后自动归一为亿元；
        # 若 shares 是"份"（数值偏大），归一为亿份后再乘。
        median_shares = shares.dropna().median()
        if median_shares and median_shares > 1e6:  # 单位是"份" → 亿份
            scale = scale / 1e8
        return scale.where(scale >= 0)

    # 3) 回退：发行份额 × 面值（发行规模近似口径；亿份 × 元/份 = 亿元）
    if "issue_amount" in d.columns:
        shares = pd.to_numeric(d["issue_amount"], errors="coerce")
        if "p_value" in d.columns:
            face = pd.to_numeric(d["p_value"], errors="coerce").fillna(1.0)
        else:
            face = pd.Series(1.0, index=d.index)
        scale = shares * face
        median_shares = shares.dropna().median()
        if median_shares and median_shares > 1e6:  # 单位是"份" → 亿份
            scale = scale / 1e8
        return scale.where(scale >= 0)

    # 4) 不可用
    return pd.Series(float("nan"), index=d.index)


def build_size_distribution(df):
    """规模分布：按基金类型汇总"总规模(亿元)"，规模占比为主口径。

    同时保留"基金数量 / 数量占比"作为辅助口径（数量为该类型全部基金）。
    无规模数据的基金不计入总规模，覆盖率通过 `dist.attrs["scale_coverage"]`
    = (known_n, total_n) 暴露，报告/洞察可据此提示。
    """
    d = df.copy()
    d["scale_yi"] = compute_fund_scale(d)
    known = d["scale_yi"].notna() & (d["scale_yi"] > 0)
    known_n = int(known.sum())
    total_n = int(len(d))

    rows = []
    for ft in sorted(d["fund_type"].dropna().unique()):
        sub = d[d["fund_type"] == ft]
        rows.append({
            "基金类型": ft,
            "总规模(亿)": round(sub.loc[known[sub.index], "scale_yi"].sum(), 2) if known.any() else 0.0,
            "基金数量": len(sub),
        })

    dist = pd.DataFrame(rows)
    total_scale = dist["总规模(亿)"].sum()
    if total_scale > 0:
        dist["规模占比(%)"] = (dist["总规模(亿)"] / total_scale * 100).round(2)
    else:
        dist["规模占比(%)"] = 0.0
    dist["数量占比(%)"] = (dist["基金数量"] / total_n * 100).round(2) if total_n else 0.0
    # 记录规模口径，供报告/洞察标注
    if any(c in d.columns for c in NET_ASSET_COLS):
        basis = "净资产"
    elif "unit_nav" in d.columns:
        basis = "份额×单位净值"
    elif "issue_amount" in d.columns:
        basis = "发行份额×面值（近似，仅反映成立时规模）"
    else:
        basis = "无规模字段"
    dist.attrs["scale_coverage"] = (known_n, total_n)
    dist.attrs["scale_basis"] = basis
    return dist


def build_fee_distribution(df):
    return _build_distribution(df["fee_bin"], label_col="费率区间", reindex_map=FEE_LABELS)


def build_status_distribution(df):
    return _build_distribution(df["status_cn"], label_col="状态")


# ── AI 洞察 ──────────────────────────────────────────────


def generate_insights(data: ReportData) -> list[str]:
    """基于数据自动生成洞察段落（无 AI API 依赖）。"""
    insights = []

    # 1. 市场结构（规模口径）
    size_sorted = data.size_dist.sort_values("总规模(亿)", ascending=False)
    top_type = size_sorted.iloc[0]
    if top_type["总规模(亿)"] > 0:
        insights.append(
            f"市场以「{top_type['基金类型']}」规模最大，"
            f"总规模 {top_type['总规模(亿)']:,.2f} 亿元，规模占比 {top_type['规模占比(%)']}%。"
        )
    else:
        # 无规模数据时回退到数量口径
        insights.append(
            f"市场以「{top_type['基金类型']}」为主，"
            f"共 {top_type['基金数量']:,} 只，数量占比 {top_type['数量占比(%)']}%（数据源未提供规模字段）。"
        )

    # 1b. 规模数据覆盖率与口径
    coverage = data.size_dist.attrs.get("scale_coverage")
    basis = data.size_dist.attrs.get("scale_basis", "")
    if coverage:
        known_n, total_n = coverage
        if known_n < total_n:
            pct = known_n / total_n * 100
            insights.append(
                f"规模数据覆盖 {known_n:,}/{total_n:,} 只基金（{pct:.1f}%），"
                f"未覆盖基金不计入规模统计。"
            )
    if basis and "近似" in basis:
        insights.append(
            f"⚠️ 规模口径为{basis}，与真实净资产存在偏差，仅供参考。"
        )

    # 2. ETF/LOF/FOF 概况
    etf_total = data.cross["ETF"].sum()
    lof_total = data.cross["LOF"].sum()
    fof_total = data.cross["FOF"].sum()
    insights.append(
        f"ETF 基金 {etf_total:,} 只（占 {etf_total/data.fund_count*100:.1f}%），"
        f"LOF {lof_total} 只，FOF {fof_total} 只。"
    )

    # 3. 费率结构（按费率区间标签精确匹配，避免“中等偏低”被“低”字误伤）
    high_fee = data.fee_dist[data.fee_dist["费率区间"].isin(["高 (1.0~1.5%)", "很高 (1.5~2.0%)", "极高 (>2.0%)"])]
    high_fee_pct = high_fee["占比(%)"].sum()
    low_fee = data.fee_dist[data.fee_dist["费率区间"].isin(["极低 (<0.25%)", "低 (0.25~0.5%)"])]
    low_fee_pct = low_fee["占比(%)"].sum()
    insights.append(
        f"费率分布呈两极分化：低费率基金（<0.5%）占 {low_fee_pct:.1f}%，"
        f"高费率基金（>1.0%）占 {high_fee_pct:.1f}%。"
    )

    # 4. 市场健康度
    active = data.status_dist[data.status_dist["状态"] == "运作中"]
    terminated = data.status_dist[data.status_dist["状态"] == "已终止/清盘"]
    if not active.empty and not terminated.empty:
        active_pct = active.iloc[0]["占比(%)"]
        term_pct = terminated.iloc[0]["占比(%)"]
        insights.append(
            f"市场健康度良好：{active_pct:.1f}% 基金正常运作，"
            f"{term_pct:.1f}% 已终止/清盘。"
        )

    # 5. 货币基金费率特色
    money_market = data.df[data.df["fund_type"] == "货币市场型"]
    if not money_market.empty:
        mm_avg_fee = (money_market["m_fee"].fillna(0) + money_market["c_fee"].fillna(0)).mean()
        insights.append(
            f"货币市场型基金平均总费率仅 {mm_avg_fee:.3f}%，"
            f"为全市场最低费率类别。"
        )

    return insights


# ── 输出：终端 ────────────────────────────────────────────


def _left_col_for(section_id: str) -> str:
    return {"cross": "基金类型", "size_dist": "基金类型",
            "fee_dist": "费率区间", "status_dist": "状态"}[section_id]


_FUND_DETAIL_FIELDS = [
    ("基金名称", "name"), ("基金代码", "symbol"), ("基金类型", "fund_type"),
    ("投资类型", "invest_type"), ("运作方式", "type"), ("基金管理人", "management"),
    ("基金托管人", "custodian"), ("管理费率", "m_fee", "{:.2f}%"),
    ("托管费率", "c_fee", "{:.2f}%"), ("业绩比较基准", "benchmark"),
    ("成立日期", "found_date"), ("发行日期", "issue_date"),
    ("上市日期", "list_date"), ("退市日期", "delist_date"),
    ("到期日期", "due_date"), ("发行份额(亿)", "issue_amount"),
    ("存续年限", "duration_year", "{:.1f}"), ("面值", "p_value"),
    ("申购起始日", "purc_startdate"), ("赎回起始日", "redm_startdate"),
]


def print_fund_detail(data: ReportData):
    """打印单只基金详细信息。"""
    row = data.df.iloc[0]
    console.print()
    console.print(Panel(
        f"[bold cyan]🔍 {row.get('name', '')} ({row.get('symbol', '')})[/bold cyan]",
        box=box.ROUNDED,
    ))
    t = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
    t.add_column("字段", style="bold", width=16)
    t.add_column("值")
    for field in _FUND_DETAIL_FIELDS:
        key = field[1]
        val = row.get(key)
        if val is None:
            continue
        if isinstance(val, float) and pd.isna(val):
            continue
        if isinstance(val, str) and val.strip().lower() in ("nan", "none", "null", ""):
            continue  # 数据源的 'NaN' 字符串占位符
        fmt = field[2] if len(field) > 2 else "{}"
        try:
            display = fmt.format(val)
        except (ValueError, TypeError):
            display = str(val)
        t.add_row(field[0], display)
    console.print(t)
    console.print()


_FUND_LIST_COLS = ["symbol", "name", "fund_type", "m_fee", "c_fee", "status"]


def print_fund_list(data: ReportData):
    """打印基金列表（结果 ≤ 200 只时显示）。"""
    if data.fund_count > 200:
        return
    n = min(data.fund_count, 200)
    console.print(f"\n[bold]📋 基金列表（前 {n} 只）[/bold]")
    t = Table(box=box.SIMPLE, header_style="bold cyan")
    t.add_column("代码", style="dim")
    t.add_column("名称")
    t.add_column("类型")
    t.add_column("管理费%", justify="right")
    t.add_column("托管费%", justify="right")
    t.add_column("状态")
    for _, r in data.df.head(n).iterrows():
        status_cn = _status_label(str(r.get("status", ""))) if pd.notna(r.get("status")) else "未知"
        m_fee = f"{r['m_fee']:.2f}" if pd.notna(r.get("m_fee")) else "-"
        c_fee = f"{r['c_fee']:.2f}" if pd.notna(r.get("c_fee")) else "-"
        t.add_row(
            str(r.get("symbol", "")),
            str(r.get("name", ""))[:30],
            str(r.get("fund_type", "")),
            m_fee, c_fee, status_cn,
        )
    console.print(t)


def print_terminal_report(data: ReportData, insights: list[str]):
    # 单只基金 → 显示详细信息
    if data.fund_count == 1:
        print_fund_detail(data)

    title = "全品类基金分类总览"
    if data.filter_desc:
        title += f" — {data.filter_desc}"

    console.print()
    console.print(Panel(f"[bold cyan]{title}[/bold cyan]", box=box.ROUNDED))
    console.print(f"数据范围: [green]{data.fund_count}[/green] 只基金\n")

    # 结果 ≤ 200 只时显示基金列表
    print_fund_list(data)

    for sec in REPORT_SECTIONS:
        sid = sec["id"]
        df_tbl = data.get_section_df(sid)
        left_col = _left_col_for(sid)
        console.print(f"\n[bold]{sec['icon']} {sec['title']}[/bold]")
        t = Table(box=box.SIMPLE, header_style="bold cyan")
        for col in df_tbl.columns:
            t.add_column(col, justify="right" if col != left_col else "left")
        for _, row in df_tbl.iterrows():
            t.add_row(*[str(v) for v in row])
        console.print(t)

    # 洞察
    if insights:
        console.print(f"\n[bold]🤖 AI 数据分析[/bold]")
        for ins in insights:
            console.print(f"  • {ins}")
    console.print()


# ── 输出：HTML ────────────────────────────────────────────


def _try_generate_html_report(data: ReportData, insights: list[str]) -> Optional[str]:
    try:
        import jinja2
    except ImportError:
        return None

    # 准备 ECharts 数据（规模口径）
    pie_data = []
    for _, r in data.size_dist.iterrows():
        pie_data.append({"name": r["基金类型"], "value": float(r["总规模(亿)"])})

    bar_fee_data = []
    for _, r in data.fee_dist.iterrows():
        bar_fee_data.append({"name": r["费率区间"], "value": int(r["基金数量"])})

    bar_status_data = []
    for _, r in data.status_dist.iterrows():
        bar_status_data.append({"name": r["状态"], "value": int(r["基金数量"])})

    template_str = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>全品类基金分类总览{% if filter_desc %} — {{ filter_desc }}{% endif %}</title>
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<style>
  :root {
    --primary: #533afd;
    --primary-soft: #f0eeff;
    --ink: #061b31;
    --body: #50617a;
    --muted: #8896ab;
    --canvas: #f6f9fc;
    --white: #ffffff;
    --hairline: #e3e8ee;
    --radius-card: 16px;
    --radius-sm: 6px;
    --shadow-card: 0 1px 3px rgba(0,0,0,.06), 0 1px 2px rgba(0,0,0,.04);
    --shadow-elevated: 0 4px 12px rgba(0,0,0,.08), 0 2px 4px rgba(0,0,0,.04);
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: Inter, -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif; background: var(--canvas); color: var(--body); padding: 32px 24px; font-weight: 400; -webkit-font-smoothing: antialiased; }
  .container { max-width: 1200px; margin: 0 auto; }
  h1 { font-size: 28px; font-weight: 500; color: var(--ink); letter-spacing: -.01em; margin-bottom: 4px; }
  .subtitle { font-size: 14px; color: var(--muted); margin-bottom: 32px; }
  .cards { display: flex; gap: 16px; margin-bottom: 28px; flex-wrap: wrap; }
  .card { background: var(--white); border-radius: var(--radius-card); padding: 20px 24px; box-shadow: var(--shadow-card); flex: 1; min-width: 140px; transition: box-shadow .2s; }
  .card:hover { box-shadow: var(--shadow-elevated); }
  .card .num { font-size: 30px; font-weight: 600; color: var(--ink); letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
  .card .label { font-size: 13px; color: var(--muted); margin-top: 2px; font-weight: 400; }
  .insights { background: linear-gradient(135deg, #533afd 0%, #7c5cff 100%); border-radius: var(--radius-card); padding: 28px 32px; margin-bottom: 28px; color: #fff; box-shadow: 0 4px 20px rgba(83,58,253,.25); }
  .insights h3 { font-size: 15px; font-weight: 500; margin-bottom: 14px; opacity: .85; letter-spacing: .02em; text-transform: uppercase; }
  .insights ul { list-style: none; padding: 0; }
  .insights li { padding: 5px 0; font-size: 14px; line-height: 1.6; font-weight: 400; opacity: .95; }
  .insights li::before { content: "→ "; opacity: .6; }
  .chart-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 28px; }
  .chart-card { background: var(--white); border-radius: var(--radius-card); padding: 20px; box-shadow: var(--shadow-card); }
  .chart-card h3 { font-size: 13px; font-weight: 600; color: var(--ink); letter-spacing: .01em; text-transform: uppercase; margin-bottom: 12px; }
  .chart-card .chart { width: 100%; height: 320px; }
  .chart-card.full { grid-column: 1 / -1; }
  .chart-card.full .chart { height: 240px; }
  .table-section { background: var(--white); border-radius: var(--radius-card); padding: 24px; box-shadow: var(--shadow-card); margin-bottom: 28px; }
  .table-section h3 { font-size: 13px; font-weight: 600; color: var(--ink); letter-spacing: .01em; text-transform: uppercase; margin-bottom: 16px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { color: var(--muted); font-weight: 500; padding: 8px 12px; text-align: left; border-bottom: 1px solid var(--hairline); font-size: 12px; letter-spacing: .02em; text-transform: uppercase; }
  td { padding: 10px 12px; border-bottom: 1px solid var(--hairline); color: var(--body); }
  tbody tr:hover td { background: var(--primary-soft); }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .footer { text-align: center; font-size: 12px; color: var(--muted); margin-top: 40px; padding: 16px 0; border-top: 1px solid var(--hairline); }
  @media (max-width: 768px) { .chart-grid { grid-template-columns: 1fr; } body { padding: 16px; } }
</style>
</head>
<body>
<div class="container">

<h1>基金市场分类总览</h1>
<div class="subtitle">{% if filter_desc %}{{ filter_desc }} · {% endif %}数据来源 PandaAI · {{ generated_at }}</div>

<div class="cards">
  <div class="card"><div class="num">{{ total }}</div><div class="label">基金总数</div></div>
  <div class="card"><div class="num">{{ fund_types }}</div><div class="label">基金类型</div></div>
  <div class="card"><div class="num">{{ etf_count }}</div><div class="label">ETF</div></div>
  <div class="card"><div class="num">{{ active_pct }}%</div><div class="label">运作中</div></div>
</div>

{% if is_detail %}
<div class="table-section">
  <h3>基金详情</h3>
  <table><tbody>
  {% for field in detail_fields %}<tr><th style="width:140px;background:none;color:#50617a;font-weight:500;border:none;">{{ field[0] }}</th><td style="border:none;">{{ field[1] }}</td></tr>{% endfor %}
  </tbody></table>
</div>
{% endif %}

{% if insights %}
<div class="insights">
  <h3>AI 分析</h3>
  <ul>{% for ins in insights %}<li>{{ ins }}</li>{% endfor %}</ul>
</div>
{% endif %}

<div class="chart-grid">
  <div class="chart-card">
    <h3>基金类型规模分布（亿元）</h3>
    <div class="chart" id="chartPie"></div>
  </div>
  <div class="chart-card">
    <h3>费率分布</h3>
    <div class="chart" id="chartFee"></div>
  </div>
  <div class="chart-card full">
    <h3>状态分布</h3>
    <div class="chart" id="chartStatus"></div>
  </div>
</div>

<div class="table-section">
  <h3>分类总览</h3>
  <table><thead><tr>{% for col in cross_cols %}<th>{{ col }}</th>{% endfor %}</tr></thead>
  <tbody>{% for row in cross_rows %}<tr>{% for val in row %}<td class="{% if loop.index > 1 %}num{% endif %}">{{ val }}</td>{% endfor %}</tr>{% endfor %}</tbody></table>
</div>

{% if size_rows %}
<div class="table-section">
  <h3>规模分布（{{ size_basis }}）</h3>
  <table><thead><tr>{% for col in size_cols %}<th>{{ col }}</th>{% endfor %}</tr></thead>
  <tbody>{% for row in size_rows %}<tr>{% for val in row %}<td class="{% if loop.index > 1 %}num{% endif %}">{{ val }}</td>{% endfor %}</tr>{% endfor %}</tbody></table>
</div>
{% endif %}

{% if fund_list %}
<div class="table-section">
  <h3>基金列表</h3>
  <div style="max-height:400px;overflow-y:auto;border:1px solid var(--hairline);border-radius:var(--radius-sm);">
  <table><thead><tr><th>代码</th><th>名称</th><th>类型</th><th>管理费</th><th>状态</th></tr></thead>
  <tbody>{% for f in fund_list %}<tr><td style="color:var(--muted)">{{ f.symbol }}</td><td>{{ f.name }}</td><td>{{ f.ftype }}</td><td class="num">{{ f.fee }}</td><td>{{ f.status }}</td></tr>{% endfor %}</tbody></table>
  </div>
</div>
{% endif %}

<div class="footer">fund-overview · PandaAI</div>
</div>

<script>
{% autoescape false %}
var pieData = {{ pie_data }};
var feeData = {{ fee_data }};
var statusData = {{ status_data }};
{% endautoescape %}

echarts.init(document.getElementById('chartPie')).setOption({
  tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
  legend: { bottom: 0, textStyle: { fontSize: 11, color: '#50617a' } },
  color: ['#533afd','#7c5cff','#a78bfa','#c4b5fd','#ddd6fe','#ede9fe','#2dd4bf','#f472b6','#fb923c'],
  series: [{ type: 'pie', radius: ['35%', '62%'], center: ['50%', '44%'], label: { show: false }, data: pieData, emphasis: { itemStyle: { shadowBlur: 8, shadowColor: 'rgba(83,58,253,.2)' } } }]
});

echarts.init(document.getElementById('chartFee')).setOption({
  tooltip: { trigger: 'axis' },
  grid: { left: 50, right: 16, top: 16, bottom: 48 },
  xAxis: { type: 'category', data: feeData.map(function(d){return d.name;}), axisLabel: { rotate: 30, fontSize: 10, color: '#8896ab' }, axisLine: { lineStyle: { color: '#e3e8ee' } } },
  yAxis: { type: 'value', axisLabel: { fontSize: 10, color: '#8896ab' }, splitLine: { lineStyle: { color: '#f0f2f5' } } },
  series: [{ type: 'bar', data: feeData.map(function(d){return d.value;}), itemStyle: { color: '#533afd', borderRadius: [3,3,0,0], opacity: .85 }, barWidth: '55%' }]
});

echarts.init(document.getElementById('chartStatus')).setOption({
  tooltip: { trigger: 'axis' },
  grid: { left: 50, right: 16, top: 16, bottom: 32 },
  xAxis: { type: 'category', data: statusData.map(function(d){return d.name;}), axisLabel: { fontSize: 12, color: '#50617a' }, axisLine: { lineStyle: { color: '#e3e8ee' } } },
  yAxis: { type: 'value', axisLabel: { fontSize: 10, color: '#8896ab' }, splitLine: { lineStyle: { color: '#f0f2f5' } } },
  series: [{ type: 'bar', data: statusData.map(function(d){return d.value;}), itemStyle: { color: function(p){ return ['#533afd','#f87171','#94a3b8'][p.dataIndex]; }, borderRadius: [3,3,0,0] }, barWidth: '40%' }]
});

window.addEventListener('resize', function(){
  document.querySelectorAll('.chart').forEach(function(c){ echarts.getInstanceByDom(c) && echarts.getInstanceByDom(c).resize(); });
});
</script>
</body>
</html>"""
    template = jinja2.Template(template_str)

    # 统计数据卡片
    active_row = data.status_dist[data.status_dist["状态"] == "运作中"]
    active_pct = active_row.iloc[0]["占比(%)"] if not active_row.empty else 0

    sections_config = []
    for sec in REPORT_SECTIONS:
        sid = sec["id"]
        df_tbl = data.get_section_df(sid)
        sections_config.append({
            "icon": sec["icon"], "title": sec["title"],
            "cols": list(df_tbl.columns),
            "rows": [list(r) for _, r in df_tbl.iterrows()],
        })

    import json
    # 构建基金列表数据（≤ 200 只时）
    fund_list = []
    if data.fund_count <= 200:
        for _, r in data.df.iterrows():
            fund_list.append({
                "symbol": str(r.get("symbol", "")),
                "name": str(r.get("name", ""))[:28],
                "ftype": str(r.get("fund_type", "")),
                "fee": f"{r['m_fee']:.2f}%" if pd.notna(r.get("m_fee")) else "-",
                "status": _status_label(str(r.get("status", ""))) if pd.notna(r.get("status")) else "未知",
            })

    # 构建单只基金详情数据
    is_detail = data.fund_count == 1
    detail_fields = []
    if is_detail:
        row = data.df.iloc[0]
        for f in _FUND_DETAIL_FIELDS:
            key = f[1]
            val = row.get(key)
            if val is None or (isinstance(val, float) and pd.isna(val)):
                continue
            fmt = f[2] if len(f) > 2 else "{}"
            try:
                display = fmt.format(val)
            except (ValueError, TypeError):
                display = str(val)
            detail_fields.append((f[0], display))

    html = template.render(
        filter_desc=data.filter_desc,
        total=data.fund_count,
        fund_types=len(data.size_dist),
        etf_count=int(data.cross["ETF"].sum()),
        active_pct=active_pct,
        is_detail=is_detail,
        detail_fields=detail_fields,
        fund_list=fund_list,
        insights=insights,
        cross_cols=list(data.cross.columns),
        cross_rows=[list(r) for _, r in data.cross.iterrows()],
        size_cols=list(data.size_dist.columns),
        size_rows=[list(r) for _, r in data.size_dist.iterrows()],
        size_basis=data.size_dist.attrs.get("scale_basis", "口径未知"),
        pie_data=json.dumps(pie_data, ensure_ascii=False),
        fee_data=json.dumps(bar_fee_data, ensure_ascii=False),
        status_data=json.dumps(bar_status_data, ensure_ascii=False),
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )
    return html


def write_html_report(html: str, path: str):
    p = Path(path)
    p.write_text(html, encoding="utf-8")
    console.print(f"[green]HTML 报告已生成:[/green] {p.resolve()}")


# ── 过滤 ──────────────────────────────────────────────────


def apply_filters(df: pd.DataFrame, args) -> tuple[pd.DataFrame, str]:
    desc_parts = []
    if args.symbol:
        df = df[df["symbol"] == args.symbol]
        desc_parts.append(f"symbol={args.symbol}")
    if args.search:
        df = df[df["name"].str.contains(args.search, na=False, case=False)]
        desc_parts.append(f"搜索「{args.search}」")
    if args.fund_type:
        ft = args.fund_type
        try:
            st = FundSubType(ft.upper())
            df = df[df["name"].str.contains(st.value, na=False, regex=False)]
            desc_parts.append(f"子类={st.value}")
        except ValueError:
            df = df[df["fund_type"] == ft]
            desc_parts.append(f"类型={ft}")
    return df, " ".join(desc_parts)


# ── CLI ───────────────────────────────────────────────────


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="全品类基金分类总览 — 基于 PandaAI 数据",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--fund-type", help='基金类型（如 "股票型" / "ETF" / "LOF"）')
    p.add_argument("--symbol", help='基金代码（如 "000001.OF"）')
    p.add_argument("--search", help='按名称搜索（如 "华夏"）')
    p.add_argument("--no-html", action="store_true", help="不生成 HTML")
    p.add_argument("--output", choices=["terminal", "html", "all"], default="all")
    p.add_argument("--save", help="HTML 保存路径（默认当前目录）")
    return p.parse_args(argv)


# ── 主流程 ────────────────────────────────────────────────


def main(argv=None):
    args = parse_args(argv)

    console.print("[dim]正在登录 PandaAI...[/dim]")
    token = pandata_login()
    console.print("[dim]正在获取基金数据...[/dim]")
    raw = fetch_all_funds(token)
    df = process_funds(raw)
    df, filter_desc = apply_filters(df, args)

    if df.empty:
        console.print("[yellow]没有匹配的基金[/yellow]")
        sys.exit(0)

    data = ReportData(
        df=df,
        cross=build_cross_table(df),
        size_dist=build_size_distribution(df),
        fee_dist=build_fee_distribution(df),
        status_dist=build_status_distribution(df),
        filter_desc=filter_desc,
    )
    insights = generate_insights(data)

    want_terminal = args.output in ("terminal", "all")
    want_html = args.output in ("html", "all") and not args.no_html

    if want_terminal:
        print_terminal_report(data, insights)

    if want_html:
        html = _try_generate_html_report(data, insights)
        if html is None:
            console.print("[yellow]jinja2 未安装，跳过 HTML 报告[/yellow]")
        else:
            if args.save:
                save_path = args.save
            else:
                ts = datetime.now().strftime('%Y%m%d_%H%M%S')
                if args.symbol:
                    slug = f"单只_{args.symbol}"
                elif args.search:
                    slug = f"搜索_{args.search}"
                elif args.fund_type:
                    slug = f"类型_{args.fund_type}"
                else:
                    slug = "全量"
                save_path = f"fund_{slug}_{ts}.html"
            write_html_report(html, save_path)


if __name__ == "__main__":
    main()
