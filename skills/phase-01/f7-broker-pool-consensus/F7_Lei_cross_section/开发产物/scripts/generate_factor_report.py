import html
import json
from datetime import datetime
from pathlib import Path

import pandas as pd


def repo_root_from_script():
    return Path(__file__).resolve().parents[2]


def fmt_num(value, digits=4):
    if pd.isna(value):
        return "-"
    return f"{float(value):,.{digits}f}"


def fmt_pct(value, digits=2):
    if pd.isna(value):
        return "-"
    return f"{float(value) * 100:.{digits}f}%"


def esc(value):
    return html.escape(str(value))


def table_html(df, columns=None, formatters=None, max_rows=None):
    if columns is not None:
        df = df[columns]
    if max_rows is not None:
        df = df.head(max_rows)
    formatters = formatters or {}
    header = "".join(f"<th>{esc(col)}</th>" for col in df.columns)
    body_rows = []
    for _, row in df.iterrows():
        cells = []
        for col in df.columns:
            value = row[col]
            text = formatters.get(col, lambda x: "-" if pd.isna(x) else x)(value)
            cells.append(f"<td>{esc(text)}</td>")
        body_rows.append(f"<tr>{''.join(cells)}</tr>")
    return f"<table><thead><tr>{header}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>"


def metric_card(label, value, note=""):
    note_html = f"<small>{esc(note)}</small>" if note else ""
    return f"<div class=\"metric\"><span>{esc(label)}</span><strong>{esc(value)}</strong>{note_html}</div>"


def bar_rows(df, label_col, value_col, max_value=None, value_formatter=None):
    if df.empty:
        return "<p class=\"empty\">暂无数据</p>"
    max_value = max_value if max_value is not None else df[value_col].max()
    value_formatter = value_formatter or (lambda x: x)
    rows = []
    for _, row in df.iterrows():
        pct = 0 if max_value == 0 else max(0, min(100, float(row[value_col]) / float(max_value) * 100))
        rows.append(
            "<div class=\"bar-row\">"
            f"<span>{esc(row[label_col])}</span>"
            "<div class=\"bar-track\">"
            f"<div class=\"bar-fill\" style=\"width:{pct:.2f}%\"></div>"
            "</div>"
            f"<strong>{esc(value_formatter(row[value_col]))}</strong>"
            "</div>"
        )
    return "".join(rows)


def compute_quantile_returns(panel):
    horizons = ["ret_1d", "ret_5d", "ret_10d"]
    rows = []
    for horizon in horizons:
        temp = panel[["date", "underlying", "factor_value", horizon]].dropna().copy()
        if temp.empty:
            continue

        grouped = []
        for _, group in temp.groupby("date", sort=False):
            group = group.copy()
            ranks = group["factor_value"].rank(method="first")
            group["quantile"] = pd.qcut(ranks, 4, labels=["Q1低", "Q2", "Q3", "Q4高"])
            grouped.append(group)
        temp = pd.concat(grouped, ignore_index=True)
        qret = temp.groupby("quantile", observed=True)[horizon].mean()
        rows.append(
            {
                "horizon": horizon.replace("ret_", "").upper(),
                "Q1低": qret.get("Q1低", float("nan")),
                "Q2": qret.get("Q2", float("nan")),
                "Q3": qret.get("Q3", float("nan")),
                "Q4高": qret.get("Q4高", float("nan")),
                "多空(Q4-Q1)": qret.get("Q4高", float("nan")) - qret.get("Q1低", float("nan")),
            }
        )
    return pd.DataFrame(rows)


def build_report(root):
    factor_path = root / "生产产物" / "factor_result.csv"
    panel_path = root / "开发产物" / "main_factor_panel.csv"
    ic_path = root / "展示图片" / "rank_ic_summary.csv"
    coverage_path = root / "展示图片" / "universe_coverage_summary.csv"
    output_path = root / "factor_report.html"

    factor = pd.read_csv(factor_path, encoding="utf-8-sig")
    panel = pd.read_csv(panel_path, encoding="utf-8-sig")
    ic = pd.read_csv(ic_path, encoding="utf-8-sig")
    coverage = pd.read_csv(coverage_path, encoding="utf-8-sig")

    for frame in [factor, panel]:
        frame["trade_date"] = frame["trade_date"].astype(str)
        frame["date_label"] = pd.to_datetime(frame["trade_date"], format="%Y%m%d", errors="coerce").dt.strftime("%Y-%m-%d")

    latest_date = factor["trade_date"].max()
    latest_label = pd.to_datetime(latest_date, format="%Y%m%d").strftime("%Y-%m-%d")
    latest = factor[factor["trade_date"] == latest_date].copy()

    signal_counts = (
        factor["signal"]
        .value_counts()
        .rename_axis("signal")
        .reset_index(name="count")
        .sort_values("signal")
    )
    signal_counts["share"] = signal_counts["count"] / signal_counts["count"].sum()

    exchange_summary = (
        factor.groupby("exchange")
        .agg(
            rows=("factor_value", "size"),
            underlyings=("underlying", "nunique"),
            avg_factor=("factor_value", "mean"),
            avg_score=("score", "mean"),
            avg_consensus=("consensus_ratio", "mean"),
            active_brokers=("active_core_brokers", "mean"),
        )
        .reset_index()
        .sort_values("rows", ascending=False)
    )

    coverage["coverage_rate"] = coverage["effective"] / coverage["target"]
    quantile_returns = compute_quantile_returns(panel)

    top_latest = latest.sort_values("factor_value", ascending=False).head(12)
    bottom_latest = latest.sort_values("factor_value", ascending=True).head(12)
    strongest_latest = latest.assign(abs_factor=latest["factor_value"].abs()).sort_values("abs_factor", ascending=False).head(12)

    ic = ic.sort_values("horizon")
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    date_min = factor["date_label"].min()
    date_max = factor["date_label"].max()
    best_ic = ic.loc[ic["mean_rank_ic"].abs().idxmax()]
    best_ic_text = (
        f"{best_ic['horizon']} horizon 的平均 Rank IC 绝对值最高，"
        f"mean Rank IC 为 {fmt_num(best_ic['mean_rank_ic'])}，"
        f"IC 为正的日期占比为 {fmt_pct(best_ic['positive_ratio'])}。"
    )
    quantile_notes = []
    for _, row in quantile_returns.iterrows():
        ls_value = row["多空(Q4-Q1)"]
        direction = "为正" if ls_value > 0 else "为负" if ls_value < 0 else "接近 0"
        quantile_notes.append(f"{row['horizon']} 多空收益 {direction}，Q4高 减 Q1低 为 {fmt_pct(ls_value, 4)}。")
    quantile_note_html = "".join(f"<li>{esc(note)}</li>" for note in quantile_notes)

    summary_cards = "".join(
        [
            metric_card("样本行数", f"{len(factor):,}", f"{date_min} 至 {date_max}"),
            metric_card("覆盖品种", f"{factor['underlying'].nunique():,}", f"{factor['exchange'].nunique()} 个交易所"),
            metric_card("最新截面", latest_label, f"{len(latest):,} 个品种"),
            metric_card("因子均值", fmt_num(factor["factor_value"].mean()), f"标准差 {fmt_num(factor['factor_value'].std())}"),
            metric_card("平均共识比例", fmt_pct(factor["consensus_ratio"].mean()), f"阈值 {fmt_num(factor['consensus_threshold'].median(), 2)}"),
            metric_card("平均活跃核心席位", fmt_num(factor["active_core_brokers"].mean(), 2), "每日每品种"),
        ]
    )

    ic_table = table_html(
        ic,
        ["horizon", "days", "mean_rank_ic", "median_rank_ic", "positive_ratio"],
        {
            "mean_rank_ic": lambda x: fmt_num(x),
            "median_rank_ic": lambda x: fmt_num(x),
            "positive_ratio": lambda x: fmt_pct(x),
        },
    )
    coverage_table = table_html(
        coverage,
        ["exchange", "target", "effective", "missing", "coverage_rate"],
        {"coverage_rate": lambda x: fmt_pct(x)},
    )
    exchange_table = table_html(
        exchange_summary,
        ["exchange", "rows", "underlyings", "avg_factor", "avg_score", "avg_consensus", "active_brokers"],
        {
            "avg_factor": lambda x: fmt_num(x),
            "avg_score": lambda x: fmt_num(x, 2),
            "avg_consensus": lambda x: fmt_pct(x),
            "active_brokers": lambda x: fmt_num(x, 2),
        },
    )
    signal_table = table_html(
        signal_counts,
        ["signal", "count", "share"],
        {"share": lambda x: fmt_pct(x)},
    )
    quantile_table = table_html(
        quantile_returns,
        ["horizon", "Q1低", "Q2", "Q3", "Q4高", "多空(Q4-Q1)"],
        {col: lambda x: fmt_pct(x, 4) for col in ["Q1低", "Q2", "Q3", "Q4高", "多空(Q4-Q1)"]},
    )
    latest_columns = ["underlying", "symbol", "exchange", "factor_value", "score", "rank", "signal", "consensus_ratio", "active_core_brokers"]
    latest_formatters = {
        "factor_value": lambda x: fmt_num(x),
        "score": lambda x: fmt_num(x, 2),
        "consensus_ratio": lambda x: fmt_pct(x),
        "active_core_brokers": lambda x: fmt_num(x, 0),
    }

    signal_bars = bar_rows(
        signal_counts.assign(signal_label=signal_counts["signal"].map({-1: "空头信号 -1", 0: "观望 0", 1: "多头信号 1"}).fillna(signal_counts["signal"].astype(str))),
        "signal_label",
        "count",
        value_formatter=lambda x: f"{int(x):,}",
    )
    coverage_bars = bar_rows(
        coverage.sort_values("coverage_rate", ascending=False),
        "exchange",
        "coverage_rate",
        max_value=1,
        value_formatter=lambda x: fmt_pct(x),
    )
    ic_bars = bar_rows(
        ic.assign(abs_ic=ic["mean_rank_ic"].abs()),
        "horizon",
        "abs_ic",
        value_formatter=lambda x: fmt_num(x),
    )

    field_definitions = pd.DataFrame(
        [
            {"字段": "factor_value", "含义": "最终因子值，带方向。正值表示核心席位整体偏多，负值表示核心席位整体偏空，绝对值越大表示共识越强。"},
            {"字段": "consensus_ratio", "含义": "方向一致的一侧在核心席位方向性持仓变化中的权重占比，用来衡量多空哪一边更占优。"},
            {"字段": "consensus_direction", "含义": "共识方向。1 表示多头共识，-1 表示空头共识，0 表示无有效方向。"},
            {"字段": "active_core_brokers", "含义": "当日该品种有方向性持仓变化的核心席位数量。"},
            {"字段": "bullish_core_brokers / bearish_core_brokers", "含义": "当日判断为多头/空头方向的核心席位数量。"},
            {"字段": "score", "含义": "将 factor_value 转换到 0-100 的横截面评分，便于同日品种间比较。"},
            {"字段": "rank", "含义": "按 factor_value 从高到低排序的日度横截面排名。"},
            {"字段": "signal", "含义": "交易方向信号。只有 consensus_ratio 达到阈值时才给出 1 或 -1，否则为 0。"},
        ]
    )
    field_table = table_html(field_definitions)

    report_meta = {
        "factor_id": "F7",
        "factor_name": "Scientific Broker Pool Consensus Follow Factor",
        "source_files": [
            str(factor_path.relative_to(root)),
            str(panel_path.relative_to(root)),
            str(ic_path.relative_to(root)),
            str(coverage_path.relative_to(root)),
        ],
        "generated_at": generated_at,
    }

    html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>F7 Factor Report</title>
  <style>
    :root {{
      --bg: #f5f6f8;
      --panel: #ffffff;
      --text: #1f252d;
      --muted: #607080;
      --line: #dce2ea;
      --accent: #2267a8;
      --accent-soft: #e8f1fa;
      --green: #17864f;
      --red: #ba3a2b;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", Arial, sans-serif;
      line-height: 1.5;
    }}
    main {{
      width: min(1180px, calc(100% - 32px));
      margin: 28px auto 46px;
    }}
    header {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 18px;
      margin-bottom: 18px;
    }}
    h1, h2, h3, p {{ margin-top: 0; }}
    h1 {{
      margin-bottom: 6px;
      font-size: 30px;
      letter-spacing: 0;
    }}
    h2 {{
      margin-bottom: 14px;
      font-size: 19px;
      letter-spacing: 0;
    }}
    h3 {{
      margin-bottom: 10px;
      font-size: 16px;
      letter-spacing: 0;
    }}
    .meta {{
      color: var(--muted);
      margin-bottom: 0;
      font-size: 14px;
    }}
    .toolbar {{
      display: flex;
      gap: 12px;
      align-items: center;
      flex-wrap: wrap;
    }}
    label {{
      color: var(--muted);
      font-size: 14px;
    }}
    select {{
      min-width: 178px;
      margin-left: 8px;
      padding: 8px 30px 8px 10px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: #fff;
      color: var(--text);
      font: inherit;
    }}
    .metric-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }}
    .metric, .panel {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: 0 1px 2px rgba(20, 31, 47, 0.04);
    }}
    .metric {{
      padding: 16px;
      min-height: 104px;
    }}
    .metric span, .metric small {{
      display: block;
      color: var(--muted);
      font-size: 13px;
    }}
    .metric strong {{
      display: block;
      margin: 4px 0;
      font-size: 25px;
    }}
    .panel {{
      padding: 18px;
      margin-top: 16px;
    }}
    .view {{ display: none; }}
    .view.active {{ display: block; }}
    .split {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 16px;
    }}
    .table-wrap {{
      overflow-x: auto;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
    }}
    table {{
      width: 100%;
      min-width: 720px;
      border-collapse: collapse;
    }}
    th, td {{
      padding: 10px 11px;
      border-bottom: 1px solid var(--line);
      text-align: left;
      vertical-align: top;
      font-size: 14px;
    }}
    th {{
      background: #f9fafc;
      color: var(--muted);
      font-size: 13px;
      font-weight: 650;
    }}
    tr:last-child td {{ border-bottom: 0; }}
    .text-grid {{
      display: grid;
      grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr);
      gap: 16px;
    }}
    .copy {{
      color: #334050;
      font-size: 15px;
    }}
    .copy p {{
      margin-bottom: 12px;
    }}
    .copy ul, .copy ol {{
      margin: 0 0 12px 20px;
      padding: 0;
    }}
    .copy li {{
      margin: 7px 0;
    }}
    .formula {{
      margin: 12px 0;
      padding: 13px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #f8fafc;
      font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
      font-size: 13px;
      color: #253247;
      overflow-x: auto;
    }}
    .callout {{
      padding: 12px 13px;
      border-left: 4px solid var(--accent);
      background: var(--accent-soft);
      color: #25415f;
      border-radius: 6px;
      margin: 12px 0;
    }}
    .definition-list {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
      margin-top: 12px;
    }}
    .definition-item {{
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      background: #fbfcfe;
    }}
    .definition-item strong {{
      display: block;
      margin-bottom: 5px;
      color: #263243;
    }}
    .bar-row {{
      display: grid;
      grid-template-columns: 110px minmax(120px, 1fr) 86px;
      align-items: center;
      gap: 10px;
      margin: 10px 0;
      font-size: 14px;
    }}
    .bar-track {{
      height: 12px;
      background: #eef2f6;
      border-radius: 999px;
      overflow: hidden;
    }}
    .bar-fill {{
      height: 100%;
      background: var(--accent);
      border-radius: inherit;
    }}
    .note {{
      margin: 10px 0 0;
      color: var(--muted);
      font-size: 14px;
    }}
    .tag {{
      display: inline-block;
      padding: 3px 8px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent);
      font-weight: 650;
      font-size: 12px;
    }}
    pre {{
      white-space: pre-wrap;
      word-break: break-word;
      padding: 12px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: #f7f8fa;
      color: var(--muted);
      font-size: 12px;
    }}
    @media (max-width: 820px) {{
      main {{ width: min(100% - 20px, 1180px); margin-top: 18px; }}
      header, .split, .text-grid, .definition-list {{ display: block; }}
      .toolbar {{ margin-top: 12px; }}
      .metric-grid {{ grid-template-columns: 1fr; }}
      h1 {{ font-size: 24px; }}
      label, select {{ width: 100%; }}
      select {{ margin: 6px 0 0; }}
      .bar-row {{ grid-template-columns: 90px minmax(80px, 1fr) 72px; }}
    }}
  </style>
</head>
<body>
  <main>
    <header>
      <div>
        <h1>F7 因子报告</h1>
        <p class="meta">Scientific Broker Pool Consensus Follow Factor · 生成时间：{esc(generated_at)}</p>
      </div>
      <div class="toolbar">
        <label for="viewSelect">报告视图
          <select id="viewSelect">
            <option value="definition">因子定义</option>
            <option value="overview">总览</option>
            <option value="ic">Rank IC</option>
            <option value="coverage">品种覆盖</option>
            <option value="returns">分组收益</option>
            <option value="latest">最新截面</option>
            <option value="meta">数据来源</option>
          </select>
        </label>
      </div>
    </header>

    <section class="metric-grid">
      {summary_cards}
    </section>

    <section id="definition" class="view active">
      <div class="text-grid">
        <section class="panel copy">
          <h2>因子定义</h2>
          <p>F7 是一个基于期货席位持仓变化的横截面因子。它关注每个品种主力合约中一组核心席位的多空持仓变化是否形成一致方向，并把这种一致性转换为每日、每品种的 signed factor value。</p>
          <p>直观理解是：如果核心席位的持仓变化在方向上更一致、参与席位更充分、且资金权重更集中在同一方向，则因子绝对值更高；如果多空分歧较大或有效席位不足，则因子较弱。</p>
          <div class="callout">正因子值代表核心席位共识偏多，负因子值代表核心席位共识偏空。报告中的排序、分组收益和最新截面都围绕这个横截面因子值展开。</div>
          <h3>数据口径</h3>
          <ul>
            <li>资产范围：中国期货品种，使用每日主力合约口径。</li>
            <li>席位数据：使用排名席位的多头、空头持仓及持仓变化。</li>
            <li>核心席位池：按品种动态选择，在每个 underlying 内根据持仓参与度、活跃天数和席位数量上限筛选。</li>
            <li>生产主键：trade_date + symbol + factor_id。</li>
          </ul>
        </section>
        <section class="panel copy">
          <h2>计算逻辑</h2>
          <ol>
            <li>对每个交易日、品种和主力合约，读取核心席位的多空持仓变化。</li>
            <li>将多头变化记为正向贡献，将空头变化反向处理，使多空变化落到统一方向尺度。</li>
            <li>按席位汇总 directional change，并判断每个席位当日偏多、偏空或无方向。</li>
            <li>比较偏多席位和偏空席位的权重，确定共识方向与共识强度。</li>
            <li>结合方向占优程度和席位覆盖广度，得到最终因子值。</li>
          </ol>
          <div class="formula">
directional_change = change_oi(long) - change_oi(short)
broker_direction = sign(sum(directional_change by broker))
consensus_direction = 1 if bullish_weight >= bearish_weight else -1
consensus_ratio = max(bullish_weight, bearish_weight) / total_directional_weight
breadth = max(bullish_broker_count, bearish_broker_count) / active_core_brokers
factor_value = consensus_direction * consensus_ratio * breadth
          </div>
          <p>交易信号 signal 会再经过阈值过滤：当 consensus_ratio 达到阈值时输出共识方向，否则输出 0，避免把弱共识误读成有效方向。</p>
        </section>
      </div>

      <section class="panel copy">
        <h2>字段解释</h2>
        <div class="table-wrap">{field_table}</div>
      </section>
    </section>

    <section id="overview" class="view">
      <div class="split">
        <section class="panel">
          <h2>信号分布</h2>
          {signal_bars}
          <div class="table-wrap">{signal_table}</div>
        </section>
        <section class="panel">
          <h2>交易所概览</h2>
          <div class="table-wrap">{exchange_table}</div>
        </section>
      </div>
    </section>

    <section id="ic" class="view">
      <section class="panel">
        <h2>Rank IC 摘要 <span class="tag">按 horizon</span></h2>
        <div class="copy">
          <p>Rank IC 用来衡量当日因子横截面排序和未来收益横截面排序之间的 Spearman 相关性。它不直接看收益大小，而是看“因子排序是否把未来表现更好的品种排在前面”。</p>
          <div class="definition-list">
            <div class="definition-item"><strong>mean_rank_ic</strong>样本期内每日 Rank IC 的平均值。正值表示因子值越高的品种，未来收益排序整体越靠前。</div>
            <div class="definition-item"><strong>median_rank_ic</strong>每日 Rank IC 的中位数，比均值更不容易被极端日期影响。</div>
            <div class="definition-item"><strong>positive_ratio</strong>Rank IC 大于 0 的交易日占比，用来观察因子方向是否稳定。</div>
            <div class="definition-item"><strong>horizon</strong>未来收益观察窗口，例如 1D、5D、10D。</div>
          </div>
          <div class="callout">{esc(best_ic_text)}</div>
        </div>
        {ic_bars}
        <div class="table-wrap">{ic_table}</div>
        <p class="note">解读时通常同时看 mean_rank_ic 和 positive_ratio：前者看平均排序能力，后者看方向稳定性。</p>
      </section>
    </section>

    <section id="coverage" class="view">
      <section class="panel">
        <h2>品种覆盖率</h2>
        <div class="copy">
          <p>覆盖率用于说明该因子在目标期货 universe 中实际可计算的品种范围。target 是目标品种数，effective 是成功生成因子结果的品种数，missing 是缺失数量。</p>
          <p>覆盖率越高，说明该因子在横截面比较时的可用样本越完整；覆盖不足的交易所或品种需要结合席位数据可得性、主力合约映射和活跃席位数量进一步检查。</p>
        </div>
        {coverage_bars}
        <div class="table-wrap">{coverage_table}</div>
      </section>
    </section>

    <section id="returns" class="view">
      <section class="panel">
        <h2>因子分组远期收益</h2>
        <div class="copy">
          <p>分组收益用于检验因子排序是否对应未来收益差异。这里每天按 factor_value 从低到高分成四组，Q1低 是因子值最低组，Q4高 是因子值最高组。</p>
          <p>多空(Q4-Q1) 表示买入高因子组、卖出低因子组的平均远期收益差。若该值为正，说明高因子组相对低因子组表现更好；若为负，则说明排序方向可能相反或该 horizon 上表现不稳定。</p>
          <ul>
            {quantile_note_html}
          </ul>
        </div>
        <div class="table-wrap">{quantile_table}</div>
        <p class="note">每日按 factor_value 做四组分层，Q4高 为因子值最高组，多空为 Q4高 减 Q1低。</p>
      </section>
    </section>

    <section id="latest" class="view">
      <div class="toolbar panel">
        <label for="latestSelect">最新截面表
          <select id="latestSelect">
            <option value="top">因子值最高</option>
            <option value="bottom">因子值最低</option>
            <option value="strongest">绝对值最强</option>
          </select>
        </label>
        <p class="meta">截面日期：{esc(latest_label)}</p>
      </div>
      <section id="latest-top" class="panel latest-table">
        <h2>因子值最高</h2>
        <div class="table-wrap">{table_html(top_latest, latest_columns, latest_formatters)}</div>
      </section>
      <section id="latest-bottom" class="panel latest-table" hidden>
        <h2>因子值最低</h2>
        <div class="table-wrap">{table_html(bottom_latest, latest_columns, latest_formatters)}</div>
      </section>
      <section id="latest-strongest" class="panel latest-table" hidden>
        <h2>绝对值最强</h2>
        <div class="table-wrap">{table_html(strongest_latest, latest_columns, latest_formatters)}</div>
      </section>
    </section>

    <section id="meta" class="view">
      <section class="panel">
        <h2>数据来源</h2>
        <pre>{esc(json.dumps(report_meta, ensure_ascii=False, indent=2))}</pre>
      </section>
    </section>
  </main>
  <script>
    const viewSelect = document.getElementById("viewSelect");
    const views = Array.from(document.querySelectorAll(".view"));
    viewSelect.addEventListener("change", () => {{
      views.forEach((view) => view.classList.toggle("active", view.id === viewSelect.value));
    }});

    const latestSelect = document.getElementById("latestSelect");
    const latestTables = Array.from(document.querySelectorAll(".latest-table"));
    latestSelect.addEventListener("change", () => {{
      latestTables.forEach((table) => {{
        table.hidden = table.id !== `latest-${{latestSelect.value}}`;
      }});
    }});
  </script>
</body>
</html>
"""
    output_path.write_text(html_doc, encoding="utf-8")
    return output_path


if __name__ == "__main__":
    path = build_report(repo_root_from_script())
    print(f"factor_report: {path}")
