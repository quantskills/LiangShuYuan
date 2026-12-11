#!/usr/bin/env python3
"""
preferred-stock-monitor — 优先股股息 / 评级 / 信用监控

一键输出全市场优先股的多维报告（终端 + HTML），支持单只/主体/分红/成交查询。

数据源：PandaAI 7 个优先股相关 API（~73 只优先股）

Usage:
  preferred-stock-monitor                       # 全量报告（终端+HTML）
  preferred-stock-monitor --symbol 140001.SZ    # 查单只
  preferred-stock-monitor --search 宁行          # 按名称搜索
  preferred-stock-monitor --issuer 农行          # 按发行主体聚合
  preferred-stock-monitor --dividend             # 只看有分红的
  preferred-stock-monitor --active               # 只看有成交的
  preferred-stock-monitor --sort yield           # 按股息率排序
  preferred-stock-monitor --no-html              # 不生成 HTML
  preferred-stock-monitor --output html          # 只生成 HTML
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime

from data import pandata_login, fetch_all_data, process_data, apply_filters, sort_data, console
from report import print_terminal_report, generate_html_report, write_html_report


def parse_args(argv: list[str] | None = None):
    p = argparse.ArgumentParser(
        description="优先股股息 / 评级 / 信用监控 — 基于 PandaAI 数据",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--symbol", help='优先股代码（如 "140001.SZ"）')
    p.add_argument("--search", help='按名称关键词搜索（如 "宁行"）')
    p.add_argument("--issuer", help='按发行主体搜索（如 "农行"）')
    p.add_argument("--dividend", action="store_true", help="只看有分红记录的")
    p.add_argument("--active", action="store_true", help="只看近期有成交的")
    p.add_argument("--sort", choices=["yield", "ddm_yield", "volume", "amount"], help="排序方式 (yield/票面股息率, ddm_yield/DDM实际股息率, volume/发行量, amount/募集金额)")
    p.add_argument("--no-html", action="store_true", help="不生成 HTML 报告")
    p.add_argument("--output", choices=["terminal", "html", "all"], default="all")
    p.add_argument("--save", help="HTML 报告保存路径（默认自动生成）")
    p.add_argument("--date-start", default="20250101", help="数据查询起始日期 (YYYYMMDD)")
    p.add_argument("--date-end", default=datetime.now().strftime("%Y%m%d"), help="数据查询结束日期 (YYYYMMDD)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None):
    args = parse_args(argv)

    console.print("[dim]正在登录 PandaAI...[/dim]")
    token = pandata_login()

    date_range = (args.date_start, args.date_end)
    console.print("[dim]正在获取优先股数据...[/dim]")
    raw = fetch_all_data(token, date_range)

    if raw.fetch_warnings:
        console.print("[yellow]⚠️ 数据获取告警：[/yellow]")
        for w in raw.fetch_warnings:
            console.print(f"  [yellow]• {w}[/yellow]")
        console.print("  [dim]相关模块将显示为空，请确认数据源可用性。[/dim]")

    if raw.detail.empty:
        console.print("[red]错误: 未获取到优先股数据[/red]")
        sys.exit(1)

    data = process_data(raw)
    data, filter_desc = apply_filters(data, args)
    data = sort_data(data, args.sort)

    if data.detail.empty:
        console.print("[yellow]没有匹配的优先股[/yellow]")
        sys.exit(0)

    want_terminal = args.output in ("terminal", "all")
    want_html = args.output in ("html", "all") and not args.no_html

    if want_terminal:
        print_terminal_report(data, filter_desc)

    if want_html:
        html = generate_html_report(data, filter_desc)
        if html is None:
            console.print("[yellow]jinja2 未安装，跳过 HTML 报告[/yellow]")
        else:
            prefix = "preferred"
            if args.symbol:
                fname = f"{prefix}_单只_{args.symbol}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            elif args.search:
                fname = f"{prefix}_搜索_{args.search}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            elif args.issuer:
                fname = f"{prefix}_主体_{args.issuer}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            elif args.dividend:
                fname = f"{prefix}_分红_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            elif args.active:
                fname = f"{prefix}_活跃_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            else:
                fname = f"{prefix}_全量_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"

            write_html_report(html, args.save or fname)


if __name__ == "__main__":
    main()
