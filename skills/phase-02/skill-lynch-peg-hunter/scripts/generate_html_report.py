from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd


def _pct(value: Any) -> str:
    if value is None or pd.isna(value):
        return "NA"
    return f"{float(value) * 100:.2f}%"


def _num(value: Any, digits: int = 2) -> str:
    if value is None or pd.isna(value):
        return "NA"
    return f"{float(value):.{digits}f}"


def _compact_date(value: Any) -> str:
    text = str(value or "").replace("-", "")[:8]
    if len(text) != 8:
        return str(value or "")
    return f"{text[:4]}-{text[4:6]}-{text[6:8]}"


def _json_records(df: pd.DataFrame) -> str:
    return json.dumps(df.to_dict(orient="records"), ensure_ascii=False)


def _display_symbol(symbol: Any, stock_name: Any) -> str:
    symbol_text = str(symbol or "")
    name_text = "" if stock_name is None or pd.isna(stock_name) else str(stock_name).strip()
    return f"{symbol_text} {name_text}".strip()


def _load_report_data(output_dir: Path) -> dict[str, Any]:
    with (output_dir / "summary.json").open("r", encoding="utf-8") as f:
        summary = json.load(f)
    monthly = pd.read_parquet(output_dir / "monthly_returns.parquet")
    holdings = pd.read_parquet(output_dir / "holdings.parquet")

    if "stock_name" not in holdings.columns:
        holdings["stock_name"] = ""
    holdings["display_symbol"] = [
        _display_symbol(symbol, name)
        for symbol, name in zip(holdings["symbol"], holdings["stock_name"])
    ]

    name_map = (
        holdings.dropna(subset=["symbol"])
        .drop_duplicates("symbol", keep="last")
        .set_index("symbol")["stock_name"]
        .to_dict()
    )
    frequency = holdings["symbol"].value_counts().head(12).rename_axis("symbol").reset_index(name="months")
    frequency["stock_name"] = frequency["symbol"].map(name_map).fillna("")
    frequency["display_symbol"] = [
        _display_symbol(symbol, name)
        for symbol, name in zip(frequency["symbol"], frequency["stock_name"])
    ]

    latest_period = str(holdings["period"].max()) if not holdings.empty else ""
    latest = holdings[holdings["period"].astype(str).eq(latest_period)].sort_values("selection_rank").copy()
    latest = latest.head(20)

    monthly_cols = [
        "period",
        "score_date",
        "rebalance_date",
        "exit_date",
        "portfolio_return",
        "benchmark_return",
        "excess_return",
        "tradable_count",
        "portfolio_nav",
        "benchmark_nav",
        "excess_nav",
    ]
    latest_cols = [
        "selection_rank",
        "display_symbol",
        "lynch_score",
        "peg",
        "pe_ttm",
        "profit_growth_pct",
        "period_return",
        "signal",
    ]
    frequency_cols = ["display_symbol", "months"]

    return {
        "summary": summary,
        "monthly": monthly[[col for col in monthly_cols if col in monthly.columns]].copy(),
        "frequency": frequency[frequency_cols].copy(),
        "latest": latest[[col for col in latest_cols if col in latest.columns]].copy(),
        "latest_period": latest_period,
    }


def _html(data: dict[str, Any]) -> str:
    summary = data["summary"]
    metrics = summary.get("metrics", {})
    config = summary.get("config", {})
    warnings = summary.get("warnings", [])
    monthly_json = _json_records(data["monthly"])
    frequency_json = _json_records(data["frequency"])
    latest_json = _json_records(data["latest"])
    start_date = _compact_date(config.get("start_date", ""))
    end_date = _compact_date(config.get("end_date", ""))
    top_n = config.get("top_n", 20)
    latest_period = data["latest_period"]
    final_nav = 1.0 + float(metrics.get("total_return", 0.0))
    benchmark_nav = 1.0 + float(metrics.get("benchmark_total_return", 0.0))
    warning_items = "\n".join(f"<li>{item}</li>" for item in warnings)

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Peter Lynch PEG 成长股策略回测报告</title>
  <style>
    :root {{
      --bg: #f4f6f8;
      --paper: #ffffff;
      --ink: #1d2733;
      --muted: #657384;
      --line: #d9e0e7;
      --green: #167a5b;
      --blue: #246bfe;
      --red: #bd3d3a;
      --amber: #a66b00;
      --shadow: 0 16px 40px rgba(29, 39, 51, 0.08);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif;
      font-size: 15px;
      line-height: 1.55;
    }}
    .hero {{
      background:
        linear-gradient(135deg, rgba(22, 122, 91, 0.93), rgba(36, 107, 254, 0.84)),
        linear-gradient(45deg, #263642, #edf2f7);
      color: #fff;
      padding: 42px 28px 34px;
    }}
    .wrap {{ width: min(1180px, calc(100% - 40px)); margin: 0 auto; }}
    .hero h1 {{ margin: 0; font-size: 32px; line-height: 1.18; font-weight: 800; letter-spacing: 0; }}
    .hero p {{ max-width: 880px; margin: 14px 0 0; color: rgba(255,255,255,.88); font-size: 16px; }}
    .meta-row {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 22px; }}
    .meta-item {{
      border: 1px solid rgba(255,255,255,.28);
      background: rgba(255,255,255,.12);
      border-radius: 8px;
      padding: 8px 12px;
      color: rgba(255,255,255,.92);
      font-size: 13px;
    }}
    main {{ padding: 28px 0 42px; }}
    section {{ margin-top: 26px; }}
    .section-head {{ display: flex; justify-content: space-between; align-items: end; gap: 20px; margin-bottom: 14px; }}
    h2 {{ margin: 0; font-size: 21px; line-height: 1.25; letter-spacing: 0; }}
    .section-note {{ margin: 0; color: var(--muted); font-size: 13px; }}
    .grid-2 {{ display: grid; grid-template-columns: minmax(0,1.25fr) minmax(280px,.75fr); gap: 18px; }}
    .metrics-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }}
    .charts-grid {{ display: grid; grid-template-columns: minmax(0,1.15fr) minmax(320px,.85fr); gap: 18px; }}
    .panel, .metric-card {{
      background: var(--paper);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
    }}
    .panel {{ padding: 20px; }}
    .metric-card {{ padding: 16px; min-height: 112px; }}
    .metric-label {{ color: var(--muted); font-size: 13px; margin-bottom: 8px; }}
    .metric-value {{ font-size: 28px; font-weight: 800; line-height: 1.1; }}
    .metric-sub {{ color: var(--muted); font-size: 12px; margin-top: 8px; }}
    .good {{ color: var(--green); }}
    .bad {{ color: var(--red); }}
    .warn {{ color: var(--amber); }}
    .rule-list {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 14px; }}
    .rule {{ border-left: 4px solid var(--green); background: #f8fafb; padding: 11px 12px; min-height: 76px; }}
    .rule strong {{ display: block; font-size: 13px; color: var(--muted); margin-bottom: 4px; }}
    .formula-line {{ display: flex; justify-content: space-between; gap: 14px; border-bottom: 1px solid var(--line); padding: 9px 0; }}
    .formula-line:last-child {{ border-bottom: 0; }}
    .formula-name {{ color: var(--muted); white-space: nowrap; }}
    .formula-value {{ text-align: right; font-weight: 700; }}
    .chart-title {{ display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 10px; }}
    .legend {{ display: flex; flex-wrap: wrap; gap: 12px; color: var(--muted); font-size: 12px; }}
    .legend span {{ display: inline-flex; align-items: center; gap: 6px; }}
    .dot {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; }}
    .svg-chart {{ width: 100%; height: 280px; display: block; overflow: visible; }}
    .svg-chart text {{ fill: var(--muted); font-size: 11px; font-family: "Microsoft YaHei", Arial, sans-serif; }}
    .table-wrap {{ background: var(--paper); border: 1px solid var(--line); border-radius: 8px; box-shadow: var(--shadow); overflow-x: auto; }}
    table {{ width: 100%; min-width: 860px; border-collapse: collapse; font-size: 13px; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }}
    th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) {{ text-align: left; }}
    th {{ background: #f8fafb; color: var(--muted); font-weight: 700; position: sticky; top: 0; }}
    tr:last-child td {{ border-bottom: 0; }}
    .positive {{ color: var(--green); font-weight: 700; }}
    .negative {{ color: var(--red); font-weight: 700; }}
    .tag {{ display: inline-block; min-width: 54px; text-align: center; padding: 3px 8px; border: 1px solid #c7d6e2; border-radius: 8px; color: #345; background: #f6f9fb; font-size: 12px; }}
    .bar-list {{ display: grid; gap: 10px; }}
    .bar-row {{ display: grid; grid-template-columns: 150px minmax(0,1fr) 46px; gap: 10px; align-items: center; font-size: 13px; }}
    .bar-track {{ height: 12px; background: #e8eef3; border-radius: 8px; overflow: hidden; }}
    .bar-fill {{ height: 100%; background: linear-gradient(90deg, var(--green), var(--blue)); border-radius: 8px; }}
    .callout {{ border-left: 4px solid var(--amber); background: #fffaf0; padding: 14px 16px; color: #5b4630; border-radius: 8px; }}
    .callout ul {{ margin: 0; padding-left: 18px; }}
    @media (max-width: 900px) {{
      .grid-2, .charts-grid {{ grid-template-columns: 1fr; }}
      .metrics-grid {{ grid-template-columns: repeat(2, minmax(0,1fr)); }}
      .rule-list {{ grid-template-columns: 1fr; }}
      .hero h1 {{ font-size: 26px; }}
    }}
    @media (max-width: 560px) {{
      .wrap {{ width: min(100% - 24px, 1180px); }}
      .hero {{ padding: 30px 0 26px; }}
      main {{ padding-top: 20px; }}
      .metrics-grid {{ grid-template-columns: 1fr; }}
      .section-head {{ display: block; }}
      .section-note {{ margin-top: 6px; }}
    }}
  </style>
</head>
<body>
  <header class="hero">
    <div class="wrap">
      <h1>Peter Lynch PEG 成长股策略回测报告</h1>
      <p>策略以低 PEG、合理 PE、利润增长和现金流质量为核心，对 A 股全市场候选股打分；回测按月调仓，等权持有评分最高的 {top_n} 只股票。</p>
      <div class="meta-row">
        <div class="meta-item">区间：{start_date} 至 {end_date}</div>
        <div class="meta-item">市场：A 股全市场</div>
        <div class="meta-item">调仓：每月首个交易日</div>
        <div class="meta-item">持仓：Top {top_n} 等权</div>
        <div class="meta-item">价格：前复权收盘价</div>
      </div>
    </div>
  </header>

  <main class="wrap">
    <section>
      <div class="section-head">
        <h2>策略定义</h2>
        <p class="section-note">BUILD：lynch-peg-hunter</p>
      </div>
      <div class="grid-2">
        <div class="panel">
          <h2>选股逻辑</h2>
          <div class="rule-list">
            <div class="rule"><strong>PEG 估值</strong>PE 与利润增长率匹配，PEG 越低越优先。</div>
            <div class="rule"><strong>成长质量</strong>偏好 15% 至 30% 的利润增长，过低或过高均降权。</div>
            <div class="rule"><strong>财务质量</strong>净利润为正、经营现金流转化强、现金占市值更高时加分。</div>
            <div class="rule"><strong>风险阻断</strong>非正利润、非正 PE、PEG 过高、增长缺失等样本降级。</div>
          </div>
        </div>
        <div class="panel">
          <h2>评分构成</h2>
          <div class="formula-line"><span class="formula-name">PEG 分</span><span class="formula-value">最高 35</span></div>
          <div class="formula-line"><span class="formula-name">成长分</span><span class="formula-value">最高 25</span></div>
          <div class="formula-line"><span class="formula-name">估值分</span><span class="formula-value">最高 10</span></div>
          <div class="formula-line"><span class="formula-name">质量分</span><span class="formula-value">最高 20</span></div>
          <div class="formula-line"><span class="formula-name">一致性分</span><span class="formula-value">最高 10</span></div>
        </div>
      </div>
    </section>

    <section>
      <div class="section-head">
        <h2>核心回测结果</h2>
        <p class="section-note">基准为同区间可交易 A 股全市场等权收益</p>
      </div>
      <div class="metrics-grid">
        <div class="metric-card"><div class="metric-label">组合总收益</div><div class="metric-value good">{_pct(metrics.get("total_return"))}</div><div class="metric-sub">{metrics.get("period_count", 0)} 个持仓周期</div></div>
        <div class="metric-card"><div class="metric-label">基准总收益</div><div class="metric-value">{_pct(metrics.get("benchmark_total_return"))}</div><div class="metric-sub">全市场等权</div></div>
        <div class="metric-card"><div class="metric-label">超额收益</div><div class="metric-value {'good' if float(metrics.get('excess_total_return', 0)) >= 0 else 'bad'}">{_pct(metrics.get("excess_total_return"))}</div><div class="metric-sub">相对等权全市场</div></div>
        <div class="metric-card"><div class="metric-label">最大回撤</div><div class="metric-value warn">{_pct(metrics.get("max_drawdown"))}</div><div class="metric-sub">月度净值口径</div></div>
        <div class="metric-card"><div class="metric-label">年化收益</div><div class="metric-value good">{_pct(metrics.get("annualized_return"))}</div><div class="metric-sub">按月度收益年化</div></div>
        <div class="metric-card"><div class="metric-label">年化波动</div><div class="metric-value">{_pct(metrics.get("annualized_volatility"))}</div><div class="metric-sub">月收益年化</div></div>
        <div class="metric-card"><div class="metric-label">Sharpe RF=0</div><div class="metric-value good">{_num(metrics.get("sharpe_rf0"))}</div><div class="metric-sub">未扣交易成本</div></div>
        <div class="metric-card"><div class="metric-label">月度胜率</div><div class="metric-value good">{_pct(metrics.get("win_rate"))}</div><div class="metric-sub">组合月收益为正占比</div></div>
      </div>
    </section>

    <section>
      <div class="section-head">
        <h2>净值与月度收益</h2>
        <p class="section-note">组合净值 {final_nav:.4f}，基准净值 {benchmark_nav:.4f}</p>
      </div>
      <div class="charts-grid">
        <div class="panel">
          <div class="chart-title"><h2>净值曲线</h2><div class="legend"><span><i class="dot" style="background: var(--green);"></i>组合</span><span><i class="dot" style="background: var(--blue);"></i>基准</span></div></div>
          <svg id="navChart" class="svg-chart" viewBox="0 0 720 280" role="img" aria-label="组合和基准净值曲线"></svg>
        </div>
        <div class="panel">
          <div class="chart-title"><h2>月度收益</h2><div class="legend"><span><i class="dot" style="background: var(--green);"></i>正收益</span><span><i class="dot" style="background: var(--red);"></i>负收益</span></div></div>
          <svg id="returnChart" class="svg-chart" viewBox="0 0 520 280" role="img" aria-label="月度组合收益柱状图"></svg>
        </div>
      </div>
    </section>

    <section>
      <div class="section-head"><h2>月度明细</h2><p class="section-note">收益为调仓日至下一调仓日收盘收益</p></div>
      <div class="table-wrap">
        <table id="monthlyTable">
          <thead><tr><th>月份</th><th>评分日</th><th>调仓日</th><th>退出日</th><th>组合收益</th><th>基准收益</th><th>超额收益</th><th>可交易持仓</th></tr></thead>
          <tbody></tbody>
        </table>
      </div>
    </section>

    <section>
      <div class="section-head"><h2>持仓稳定性</h2><p class="section-note">统计进入 Top {top_n} 的月份数，股票代码后附中文名称</p></div>
      <div class="grid-2">
        <div class="panel"><h2>高频入选股票</h2><div id="frequencyBars" class="bar-list"></div></div>
        <div class="panel">
          <h2>口径提示</h2>
          <div class="callout"><ul>{warning_items}</ul></div>
        </div>
      </div>
    </section>

    <section>
      <div class="section-head"><h2>最新一期持仓</h2><p class="section-note">{latest_period} 持仓，股票代码后附中文名称</p></div>
      <div class="table-wrap">
        <table id="latestTable">
          <thead><tr><th>排名</th><th>股票</th><th>分数</th><th>PEG</th><th>PE TTM</th><th>利润增长</th><th>区间收益</th><th>信号</th></tr></thead>
          <tbody></tbody>
        </table>
      </div>
    </section>
  </main>

  <script>
    const monthlyData = {monthly_json};
    const frequencyData = {frequency_json};
    const latestHoldings = {latest_json};

    const pct = value => value === null || Number.isNaN(Number(value)) ? "NA" : `${{(Number(value) * 100).toFixed(2)}}%`;
    const num = value => value === null || Number.isNaN(Number(value)) ? "NA" : Number(value).toFixed(2);
    const cls = value => Number(value) >= 0 ? "positive" : "negative";
    const fmtDate = value => {{
      const s = String(value || "").replaceAll("-", "").slice(0, 8);
      return s.length === 8 ? `${{s.slice(0,4)}}-${{s.slice(4,6)}}-${{s.slice(6,8)}}` : String(value || "");
    }};
    const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

    function linePath(points) {{
      return points.map((p, i) => `${{i === 0 ? "M" : "L"}}${{p[0].toFixed(2)}},${{p[1].toFixed(2)}}`).join(" ");
    }}

    function drawNavChart() {{
      const svg = document.getElementById("navChart");
      const w = 720, h = 280, pad = {{ top: 22, right: 24, bottom: 42, left: 50 }};
      const innerW = w - pad.left - pad.right;
      const innerH = h - pad.top - pad.bottom;
      const values = monthlyData.flatMap(d => [Number(d.portfolio_nav), Number(d.benchmark_nav)]).filter(Number.isFinite);
      const min = Math.floor((Math.min(...values) - 0.04) * 10) / 10;
      const max = Math.ceil((Math.max(...values) + 0.04) * 10) / 10;
      const x = i => pad.left + i * innerW / Math.max(1, monthlyData.length - 1);
      const y = v => pad.top + (max - v) * innerH / (max - min);
      const p1 = monthlyData.map((d, i) => [x(i), y(Number(d.portfolio_nav))]);
      const p2 = monthlyData.map((d, i) => [x(i), y(Number(d.benchmark_nav))]);
      const ticks = [min, (min + max) / 2, max];
      let html = "";
      ticks.forEach(t => {{
        const yy = y(t);
        html += `<line x1="${{pad.left}}" y1="${{yy}}" x2="${{w - pad.right}}" y2="${{yy}}" stroke="#d9e0e7" stroke-width="1"/>`;
        html += `<text x="8" y="${{yy + 4}}">${{t.toFixed(1)}}</text>`;
      }});
      monthlyData.forEach((d, i) => {{
        if (i % 3 === 0 || i === monthlyData.length - 1) html += `<text x="${{x(i) - 22}}" y="${{h - 14}}">${{String(d.period).slice(2)}}</text>`;
      }});
      html += `<path d="${{linePath(p2)}}" fill="none" stroke="${{css("--blue")}}" stroke-width="3"/>`;
      html += `<path d="${{linePath(p1)}}" fill="none" stroke="${{css("--green")}}" stroke-width="3"/>`;
      p1.forEach(p => html += `<circle cx="${{p[0]}}" cy="${{p[1]}}" r="3" fill="${{css("--green")}}"/>`);
      p2.forEach(p => html += `<circle cx="${{p[0]}}" cy="${{p[1]}}" r="3" fill="${{css("--blue")}}"/>`);
      svg.innerHTML = html;
    }}

    function drawReturnChart() {{
      const svg = document.getElementById("returnChart");
      const w = 520, h = 280, pad = {{ top: 22, right: 18, bottom: 42, left: 48 }};
      const innerW = w - pad.left - pad.right;
      const innerH = h - pad.top - pad.bottom;
      const vals = monthlyData.map(d => Number(d.portfolio_return)).filter(Number.isFinite);
      const min = Math.min(-0.03, Math.floor((Math.min(...vals) - 0.02) * 20) / 20);
      const max = Math.max(0.03, Math.ceil((Math.max(...vals) + 0.02) * 20) / 20);
      const zero = pad.top + (max - 0) * innerH / (max - min);
      const y = v => pad.top + (max - v) * innerH / (max - min);
      const gap = 5;
      const barW = Math.max(4, (innerW - gap * (monthlyData.length - 1)) / monthlyData.length);
      let html = `<line x1="${{pad.left}}" y1="${{zero}}" x2="${{w - pad.right}}" y2="${{zero}}" stroke="#9ca8b5" stroke-width="1.2"/>`;
      [min, 0, max].forEach(t => {{
        const yy = y(t);
        html += `<line x1="${{pad.left}}" y1="${{yy}}" x2="${{w - pad.right}}" y2="${{yy}}" stroke="#d9e0e7" stroke-width="1"/>`;
        html += `<text x="5" y="${{yy + 4}}">${{pct(t)}}</text>`;
      }});
      monthlyData.forEach((d, i) => {{
        const value = Number(d.portfolio_return);
        const x0 = pad.left + i * (barW + gap);
        const y0 = value >= 0 ? y(value) : zero;
        const bh = Math.abs(y(value) - zero);
        const fill = value >= 0 ? css("--green") : css("--red");
        html += `<rect x="${{x0}}" y="${{y0}}" width="${{barW}}" height="${{Math.max(1, bh)}}" rx="3" fill="${{fill}}"/>`;
        if (i % 4 === 0 || i === monthlyData.length - 1) html += `<text x="${{x0 - 5}}" y="${{h - 14}}">${{String(d.period).slice(2)}}</text>`;
      }});
      svg.innerHTML = html;
    }}

    function fillMonthlyTable() {{
      document.querySelector("#monthlyTable tbody").innerHTML = monthlyData.map(d => `
        <tr>
          <td>${{d.period}}</td><td>${{fmtDate(d.score_date)}}</td><td>${{fmtDate(d.rebalance_date)}}</td><td>${{fmtDate(d.exit_date)}}</td>
          <td class="${{cls(d.portfolio_return)}}">${{pct(d.portfolio_return)}}</td>
          <td class="${{cls(d.benchmark_return)}}">${{pct(d.benchmark_return)}}</td>
          <td class="${{cls(d.excess_return)}}">${{pct(d.excess_return)}}</td>
          <td>${{d.tradable_count}}</td>
        </tr>`).join("");
    }}

    function fillFrequencyBars() {{
      const max = Math.max(...frequencyData.map(d => Number(d.months)));
      document.getElementById("frequencyBars").innerHTML = frequencyData.map(d => `
        <div class="bar-row">
          <span>${{d.display_symbol}}</span>
          <div class="bar-track"><div class="bar-fill" style="width: ${{(Number(d.months) / max * 100).toFixed(1)}}%;"></div></div>
          <strong>${{d.months}}月</strong>
        </div>`).join("");
    }}

    function fillLatestTable() {{
      document.querySelector("#latestTable tbody").innerHTML = latestHoldings.map(d => `
        <tr>
          <td>${{d.selection_rank}}</td><td>${{d.display_symbol}}</td><td>${{num(d.lynch_score)}}</td><td>${{num(d.peg)}}</td><td>${{num(d.pe_ttm)}}</td>
          <td class="${{cls(d.profit_growth_pct)}}">${{num(d.profit_growth_pct)}}%</td>
          <td class="${{cls(d.period_return)}}">${{pct(d.period_return)}}</td>
          <td><span class="tag">${{d.signal}}</span></td>
        </tr>`).join("");
    }}

    drawNavChart();
    drawReturnChart();
    fillMonthlyTable();
    fillFrequencyBars();
    fillLatestTable();
  </script>
</body>
</html>
"""


def generate_report(output_dir: Path, output_file: Path | None = None) -> Path:
    data = _load_report_data(output_dir)
    path = output_file or output_dir / "strategy_report.html"
    path.write_text(_html(data), encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate static HTML report for lynch-peg-hunter backtest")
    parser.add_argument("--output-dir", default="backtest-output", help="Backtest output directory")
    parser.add_argument("--html", default=None, help="Optional HTML output path")
    args = parser.parse_args()

    output_dir = Path(args.output_dir).resolve()
    output_file = Path(args.html).resolve() if args.html else None
    path = generate_report(output_dir, output_file)
    print(f"html_report={path}")


if __name__ == "__main__":
    main()
