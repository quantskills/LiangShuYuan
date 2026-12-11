"""
优先股报告层：终端 rich 输出 + HTML Jinja2 模板渲染。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

from data import PreferredStockData, SCALE_LABELS, DDM_REQUIRED_RETURN

console = Console()

_TEMPLATE_PATH = Path(__file__).parent / "template.html.jinja2"


def _make_table(df_table: pd.DataFrame, left_col: str) -> Table:
    """从 DataFrame 生成 rich Table。"""
    t = Table(box=box.SIMPLE, header_style="bold cyan")
    for col in df_table.columns:
        t.add_column(col, justify="right" if col != left_col else "left")
    for _, row in df_table.iterrows():
        t.add_row(*[str(v) for v in row])
    return t


def print_terminal_report(data: PreferredStockData, filter_desc: str):
    """打印终端报告。"""
    df = data.detail
    if df.empty:
        console.print("[yellow]没有匹配的数据[/yellow]")
        return

    title = "优先股股息 / 评级 / 信用监控"
    if filter_desc:
        title += f" — {filter_desc}"

    console.print()
    console.print(Panel(f"[bold cyan]{title}[/bold cyan]", box=box.ROUNDED))

    # 概览
    total = len(df)
    issued = df["is_issued"].sum()
    not_issued = total - issued
    with_dividend = len(set(data.dividend["symbol"])) if not data.dividend.empty else 0
    with_trading = len(set(data.trading["symbol"])) if not data.trading.empty else 0

    console.print(f"\n  共 [green]{total}[/green] 只优先股")
    console.print(f"  已发行: [green]{int(issued)}[/green]  未发行/计划中: {int(not_issued)}")
    console.print(f"  有分红记录: [green]{with_dividend}[/green]  近期有成交: [green]{with_trading}[/green]")

    # 累积/非累积统计
    if "is_accumulated" in df.columns:
        acc_dist = df["is_accumulated"].map({1: "累积", 0: "非累积"}).fillna("未知").value_counts()
        acc_desc = "  ".join(f"{k}: [green]{int(v)}[/green]" for k, v in acc_dist.items())
        console.print(f"  股息属性: {acc_desc}")

    # AT1 风险分布
    if "at1_risk" in df.columns:
        at1_dist = df["at1_risk"].value_counts()
        at1_desc = "  ".join(f"{k}: [green]{int(v)}[/green]" for k, v in at1_dist.items())
        console.print(f"  转股风险: {at1_desc}")

    # 股息排行 Top20（票面 + DDM 双口径）
    yield_cols = ["symbol", "name", "issuer", "dividend_yield", "ddm_yield", "yield_diff", "plan_progress"]
    yield_df = df[yield_cols].copy()
    yield_df["dividend_yield"] = yield_df["dividend_yield"].fillna(0)
    yield_df = yield_df.sort_values("dividend_yield", ascending=False).head(20)
    yield_df.columns = ["代码", "名称", "发行主体", "票面股息率%", "DDM股息率%", "差值", "进度"]
    console.print("\n[bold]🥇 股息率排行 Top20（票面 vs DDM 实际）[/bold]")
    console.print(_make_table(yield_df, "代码"))

    # DDM 估值排行（内在价值）
    if "ddm_value" in df.columns:
        ddm_rows = (
            df[df["ddm_value"].notna()]
            .sort_values("ddm_value", ascending=False)
            .head(10)
            [["symbol", "name", "issuer", "div_per_share", "ddm_yield", "ddm_value"]]
            .copy()
        )
        if not ddm_rows.empty:
            ddm_rows.columns = ["代码", "名称", "发行主体", "每股分红(元)", "DDM股息率%", "内在价值(元)"]
            console.print("\n[bold]💎 DDM 内在价值 Top10（每股分红 / 要求回报率 {:.1f}%）[/bold]".format(DDM_REQUIRED_RETURN * 100))
            console.print(_make_table(ddm_rows, "代码"))

    # 主体聚合
    issuer_counts = df["issuer"].value_counts().head(15).reset_index()
    issuer_counts.columns = ["发行主体", "只数"]
    console.print("\n[bold]🏛️ 发行主体分布（Top15）[/bold]")
    console.print(_make_table(issuer_counts, "发行主体"))

    # 状态分布
    progress_dist = df["plan_progress"].value_counts().reset_index()
    progress_dist.columns = ["进度状态", "只数"]
    console.print("\n[bold]🔄 进度状态分布[/bold]")
    console.print(_make_table(progress_dist, "进度状态"))

    # 发行规模分档（终端）
    scale_order = pd.CategoricalDtype(categories=SCALE_LABELS, ordered=True)
    scale_dist = df["scale_bin"].astype(scale_order).value_counts().sort_index().reset_index()
    scale_dist.columns = ["规模分档", "只数"]
    console.print("\n[bold]💰 发行规模分档[/bold]")
    console.print(_make_table(scale_dist, "规模分档"))

    # 成交活跃度
    if not data.trading.empty:
        trade_agg = (
            data.trading.groupby("symbol")
            .agg(成交笔数=("date", "count"), 成交总额=("amount", "sum"))
            .sort_values("成交总额", ascending=False)
            .head(10)
            .reset_index()
        )
        console.print("\n[bold]📊 大宗成交活跃度（Top10）[/bold]")
        console.print(_make_table(trade_agg, "symbol"))

    # 配售分析
    if not data.placement.empty:
        placement_f = data.placement[data.placement["symbol"].isin(df["symbol"])]
        if not placement_f.empty:
            # 机构类型分布
            inst_dist = placement_f["target_type"].value_counts().head(10).reset_index()
            inst_dist.columns = ["配售机构类型", "次数"]
            console.print("\n[bold]🏢 配售机构类型分布（Top10）[/bold]")
            console.print(_make_table(inst_dist, "配售机构类型"))
            # 关联交易占比
            related = placement_f["is_related_party"].eq(1).sum()
            total_p = len(placement_f)
            if total_p > 0:
                console.print(f"  关联交易占比: [yellow]{related}/{total_p}[/yellow] = [bold]{related/total_p*100:.1f}%[/bold]")

    # 优先股赎回
    if not data.shares.empty:
        redeem = data.shares[data.shares["change_reason"].str.contains("赎回", na=False)]
        if not redeem.empty:
            rd = redeem[["symbol", "change_date", "change_reason", "issue_shares"]].copy()
            rd.columns = ["代码", "变动日期", "变动原因", "股本(万股)"]
            console.print("\n[bold]🔄 近期优先股赎回[/bold]")
            console.print(_make_table(rd, "代码"))

    # 优先股自身评级
    if not data.rating.empty:
        rt = data.rating[data.rating["symbol"].isin(df["symbol"])]
        if not rt.empty:
            rd2 = rt[["symbol", "rating_agency", "rating_date", "rating_level"]].copy()
            rd2.columns = ["代码", "评级机构", "评级日期", "评级"]
            console.print("\n[bold]📋 优先股评级[/bold]")
            console.print(_make_table(rd2, "代码"))

    # 主体信用评级
    if not data.credit_rating.empty:
        cr = data.credit_rating.copy()
        if "rating_date" in cr.columns:
            cr["rating_date"] = pd.to_datetime(cr["rating_date"], format="%Y%m%d", errors="coerce")
            latest = cr.sort_values("rating_date").groupby("full_name").tail(1)
            # 关联到 detail 的 issuer
            issuer_names = dict(zip(df["name"], df["issuer"]))
            matched = []
            for _, r in latest.iterrows():
                fn = r.get("full_name", "")
                for name, issuer in issuer_names.items():
                    if issuer in fn or fn in issuer or any(w in fn for w in [issuer]):
                        matched.append({
                            "发行主体": issuer,
                            "评级": r.get("rating_level", "-"),
                            "展望": r.get("outlook", "-"),
                            "评级机构": r.get("rating_company", "-"),
                            "评级日期": str(r.get("rating_date", ""))[:10],
                        })
                        break
            if matched:
                cr_df = pd.DataFrame(matched)
                console.print("\n[bold]⭐ 发行主体信用评级[/bold]")
                console.print(_make_table(cr_df, "发行主体"))

    # AT1 / 转股风险表
    if "at1_risk" in df.columns:
        at1_cols = ["symbol", "name", "issuer", "is_accumulated", "at1_risk", "conversion_shares", "conversion_note"]
        at1_df = df[at1_cols].copy()
        at1_df["is_accumulated"] = at1_df["is_accumulated"].map({1: "累积", 0: "非累积"})
        at1_df = at1_df[at1_df["at1_risk"] == "可转股"]  # 只看有转股风险的
        if not at1_df.empty:
            at1_df = at1_df.sort_values("conversion_shares", ascending=False)
            at1_df.columns = ["代码", "名称", "发行主体", "股息属性", "转股风险", "潜在转股(万股)", "说明"]
            console.print("\n[bold]⚠️ AT1 / 转股风险清单（可转股优先股）[/bold]")
            console.print(_make_table(at1_df, "代码"))

    # 分红记录（NaN → "-"）
    if not data.dividend.empty and filter_desc != "有分红":
        div_display = data.dividend[
            ["symbol", "dividend_date", "coupon_dividend_rate",
             "dividend_pre_tax", "total_dividend_amount"]
        ].copy()
        div_display.columns = ["代码", "除权日", "股息率%", "税前股息", "分红总额(万元)"]
        for col in ("股息率%", "税前股息", "分红总额(万元)"):
            div_display[col] = div_display[col].apply(
                lambda v: "-" if pd.isna(v) else (f"{v:.2f}" if col != "分红总额(万元)" else f"{v:.0f}")
            )
        console.print("\n[bold]💰 近期分红记录[/bold]")
        console.print(_make_table(div_display, "代码"))


# ── HTML 报告 ─────────────────────────────────────────────


def generate_html_report(data: PreferredStockData, filter_desc: str) -> Optional[str]:
    """生成 HTML 报告。"""
    try:
        import jinja2
    except ImportError:
        return None

    df = data.detail
    if df.empty:
        return None

    total = len(df)
    issued = int(df["is_issued"].sum())
    with_dividend = len(set(data.dividend["symbol"])) if not data.dividend.empty else 0
    with_trading = len(set(data.trading["symbol"])) if not data.trading.empty else 0
    issuer_count = df["issuer"].nunique()

    # 股息排行 Top20（票面 + DDM 双口径）
    yield_rows = (
        df[["symbol", "name", "issuer", "dividend_yield", "ddm_yield", "yield_diff", "plan_progress"]]
        .fillna({"dividend_yield": 0})
        .sort_values("dividend_yield", ascending=False)
        .head(20)
    )
    yield_data = [
        {"symbol": r["symbol"], "name": r["name"], "issuer": r["issuer"],
         "yield": r["dividend_yield"], "ddm_yield": r["ddm_yield"],
         "yield_diff": r["yield_diff"], "progress": r["plan_progress"]}
        for _, r in yield_rows.iterrows()
    ]
    # NaN → None，模板才能正确显示 "-"（避免输出 "nan%"）
    for item in yield_data:
        for k in ("ddm_yield", "yield_diff"):
            if item[k] is not None and pd.isna(item[k]):
                item[k] = None
    show_ddm_table = any(item["ddm_yield"] is not None for item in yield_data)

    # 累积/非累积分布
    accumulation_chart = []
    if "is_accumulated" in df.columns:
        accumulation_chart = [
            {"name": {"1": "累积", "0": "非累积"}.get(str(r["is_accumulated"]), "未知"), "value": int(r["count"])}
            for _, r in df["is_accumulated"].map({1: "累积", 0: "非累积"}).fillna("未知").value_counts().reset_index().iterrows()
        ]

    # AT1 风险分布
    at1_chart = []
    if "at1_risk" in df.columns:
        at1_chart = [
            {"name": r["at1_risk"], "value": int(r["count"])}
            for _, r in df["at1_risk"].value_counts().reset_index().iterrows()
        ]

    # DDM 内在价值 Top10
    ddm_rows = []
    if "ddm_value" in df.columns:
        ddm_df = df[df["ddm_value"].notna()].sort_values("ddm_value", ascending=False).head(10)
        for _, r in ddm_df.iterrows():
            ddm_rows.append({
                "symbol": r["symbol"], "name": r["name"],
                "div": round(r["div_per_share"], 3),
                "ddm_yield": round(r["ddm_yield"], 2) if pd.notna(r["ddm_yield"]) else None,
                "value": round(r["ddm_value"], 2),
            })
    # 主体聚合
    issuer_chart = [
        {"name": r["issuer"], "value": int(r["count"])}
        for _, r in df["issuer"].value_counts().head(15).reset_index().iterrows()
    ]

    # 状态分布
    progress_chart = [
        {"name": r["plan_progress"], "value": int(r["count"])}
        for _, r in df["plan_progress"].value_counts().reset_index().iterrows()
    ]

    # 规模分布
    scale_chart = [
        {"name": str(r["scale_bin"]), "value": int(r["count"])}
        for _, r in df["scale_bin"].value_counts().reset_index().iterrows()
    ]

    # 配售机构分布
    placement_chart = []
    if not data.placement.empty:
        placement_f = data.placement[data.placement["symbol"].isin(df["symbol"])]
        if not placement_f.empty:
            placement_chart = [
                {"name": r["target_type"], "value": int(r["count"])}
                for _, r in placement_f["target_type"].value_counts().head(10).reset_index().iterrows()
            ]

    # 优先股自身评级
    rating_rows = []
    if not data.rating.empty:
        rt = data.rating[data.rating["symbol"].isin(df["symbol"])]
        for _, r in rt.iterrows():
            rating_rows.append({
                "symbol": r["symbol"],
                "agency": r.get("rating_agency", "-"),
                "date": r.get("rating_date", "-"),
                "level": r.get("rating_level", "-"),
            })

    # 主体信用评级
    credit_rows = []
    if not data.credit_rating.empty:
        cr = data.credit_rating.copy()
        if "rating_date" in cr.columns:
            cr["rating_date"] = pd.to_datetime(cr["rating_date"], format="%Y%m%d", errors="coerce")
            latest = cr.sort_values("rating_date").groupby("full_name").tail(1)
            issuer_names = dict(zip(df["name"], df["issuer"]))
            seen = set()
            for _, r in latest.iterrows():
                fn = r.get("full_name", "")
                for name, issuer in issuer_names.items():
                    if issuer in fn and issuer not in seen:
                        seen.add(issuer)
                        credit_rows.append({
                            "issuer": issuer, "level": r.get("rating_level", "-"),
                            "outlook": r.get("outlook", "-"),
                            "company": r.get("rating_company", "-"),
                            "date": str(r.get("rating_date", ""))[:10],
                        })
                        break

    # 成交活跃度
    trading_rows = []
    if not data.trading.empty:
        trade_agg = (
            data.trading.groupby("symbol")
            .agg(trades=("date", "count"), total_amount=("amount", "sum"))
            .sort_values("total_amount", ascending=False).head(10)
        )
        for symbol, row in trade_agg.iterrows():
            name = df[df["symbol"] == symbol]["name"].values
            name = name[0] if len(name) > 0 else symbol
            trading_rows.append({
                "symbol": symbol, "name": name,
                "trades": int(row["trades"]),
                "amount": f"{row['total_amount'] / 10000:.2f}",
            })

    # 全量列表（含 DDM / 条款列）
    list_cols = ["symbol", "name", "issuer", "dividend_yield", "ddm_yield",
                 "face_value", "plan_progress", "actual_issue_volume", "is_accumulated", "at1_risk"]
    list_rows = []
    for _, r in df[list_cols].iterrows():
        list_rows.append({
            "symbol": r["symbol"], "name": r["name"], "issuer": r["issuer"],
            "yield": f'{r["dividend_yield"]:.2f}%' if pd.notna(r["dividend_yield"]) else "-",
            "ddm_yield": f'{r["ddm_yield"]:.2f}%' if pd.notna(r["ddm_yield"]) else "-",
            "face_value": int(r["face_value"]) if pd.notna(r["face_value"]) else "-",
            "progress": r["plan_progress"],
            "volume": f'{r["actual_issue_volume"]:.0f}' if pd.notna(r["actual_issue_volume"]) else "-",
            "accumulated": {1: "累积", 0: "非累积"}.get(int(r["is_accumulated"]), "未知") if pd.notna(r["is_accumulated"]) else "未知",
            "at1_risk": r["at1_risk"],
        })

    # 分红记录（NaN → "-"）
    div_rows = []
    if not data.dividend.empty:
        for _, r in data.dividend.iterrows():
            name = df[df["symbol"] == r["symbol"]]["name"].values
            name = name[0] if len(name) > 0 else r["symbol"]
            div_rows.append({
                "symbol": r["symbol"], "name": name,
                "date": r.get("dividend_date", "") or "",
                "rate": f'{r.get("coupon_dividend_rate", 0):.2f}%' if pd.notna(r.get("coupon_dividend_rate")) else "-",
                "pre_tax": f'{r.get("dividend_pre_tax", 0):.2f}' if pd.notna(r.get("dividend_pre_tax")) else "-",
                "total": f'{r.get("total_dividend_amount", 0):.0f}' if pd.notna(r.get("total_dividend_amount")) else "-",
            })

    # 从文件中加载模板
    template_str = _TEMPLATE_PATH.read_text(encoding="utf-8")
    template = jinja2.Template(template_str)
    return template.render(
        filter_desc=filter_desc,
        total=total, issued=issued, issuer_count=issuer_count,
        with_dividend=with_dividend, with_trading=with_trading,
        yield_data=yield_data, issuer_chart=issuer_chart,
        progress_chart=progress_chart, scale_chart=scale_chart,
        placement_chart=placement_chart, rating_rows=rating_rows, credit_rows=credit_rows,
        trading_rows=trading_rows, div_rows=div_rows, list_rows=list_rows,
        accumulation_chart=accumulation_chart, at1_chart=at1_chart,
        ddm_rows=ddm_rows, show_ddm_table=show_ddm_table,
        ddm_required_return=DDM_REQUIRED_RETURN * 100,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


def write_html_report(html: str, path: str):
    """写入 HTML 文件（打印绝对路径）。"""
    p = Path(path)
    p.write_text(html, encoding="utf-8")
    console.print(f"[green]HTML 报告已生成:[/green] {p.resolve()}")
