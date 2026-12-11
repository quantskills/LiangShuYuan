from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd


SIGNAL_ORDER = ("arbitrage", "watch", "blocked")


def _safe_number(value: Any, digits: int = 6) -> Any:
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d")
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, digits)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _records(df: pd.DataFrame, columns: list[str], limit: int | None = None) -> list[dict[str, Any]]:
    if df.empty:
        return []
    data = df.copy()
    for col in columns:
        if col not in data.columns:
            data[col] = None
    if limit is not None:
        data = data.head(limit)
    rows: list[dict[str, Any]] = []
    for record in data[columns].to_dict(orient="records"):
        rows.append({key: _safe_number(value) for key, value in record.items()})
    return rows


def _ratio(numerator: Any, denominator: Any) -> float | None:
    try:
        numerator = float(numerator)
        denominator = float(denominator)
    except (TypeError, ValueError):
        return None
    if denominator == 0 or not math.isfinite(numerator) or not math.isfinite(denominator):
        return None
    return numerator / denominator


def _bool_sum(series: pd.Series) -> int:
    if series.empty:
        return 0
    return int(series.fillna(False).astype(bool).sum())


def _backtest_metrics(scan: pd.DataFrame) -> dict[str, Any]:
    required = {"trade_date", "fund_code", "premium_bp", "net_edge_bp", "signal"}
    if missing := required - set(scan.columns):
        raise ValueError(f"扫描结果缺少字段: {sorted(missing)}")

    df = scan[["trade_date", "fund_code", "premium_bp", "net_edge_bp", "signal"]].copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["premium_bp"] = pd.to_numeric(df["premium_bp"], errors="coerce")
    df["net_edge_bp"] = pd.to_numeric(df["net_edge_bp"], errors="coerce")
    df = df.sort_values(["fund_code", "trade_date"])
    df["next_premium_bp"] = df.groupby("fund_code")["premium_bp"].shift(-1)
    df["convergence_bp"] = df["premium_bp"].abs() - df["next_premium_bp"].abs()
    signals = df[df["signal"] == "arbitrage"].dropna(subset=["convergence_bp"])
    if signals.empty:
        return {
            "evaluated_signals": 0,
            "avg_convergence_bp": 0,
            "win_rate": 0,
            "avg_net_edge_bp": 0,
            "median_net_edge_bp": 0,
        }
    return {
        "evaluated_signals": int(len(signals)),
        "avg_convergence_bp": _safe_number(signals["convergence_bp"].mean(), 4),
        "win_rate": _safe_number((signals["convergence_bp"] > 0).mean() * 100, 2),
        "avg_net_edge_bp": _safe_number(signals["net_edge_bp"].mean(), 4),
        "median_net_edge_bp": _safe_number(signals["net_edge_bp"].median(), 4),
    }


def _date_summary(scan: pd.DataFrame) -> pd.DataFrame:
    summary = (
        scan.groupby(["trade_date", "signal"])
        .size()
        .unstack(fill_value=0)
        .reset_index()
    )
    for col in SIGNAL_ORDER:
        if col not in summary.columns:
            summary[col] = 0

    coverage = (
        scan.groupby("trade_date")
        .agg(
            rows=("fund_code", "count"),
            self_calc=("self_calc_possible", "sum"),
            avg_premium_bp=("premium_bp", "mean"),
            avg_net_edge_bp=("net_edge_bp", "mean"),
            median_cash_substitution_ratio=("cash_substitution_ratio", "median"),
        )
        .reset_index()
    )
    summary = summary.merge(coverage, on="trade_date", how="left")
    summary["self_calc_rate"] = summary.apply(
        lambda row: _ratio(row["self_calc"], row["rows"]) * 100 if _ratio(row["self_calc"], row["rows"]) is not None else None,
        axis=1,
    )
    return summary.sort_values("trade_date")


def _block_reasons(scan: pd.DataFrame) -> list[dict[str, Any]]:
    reasons: Counter[str] = Counter()
    if "block_reason" not in scan.columns:
        return []
    for text in scan["block_reason"].dropna().astype(str):
        for part in text.split(";"):
            part = part.strip()
            if part:
                reasons[part] += 1
    return [{"reason": key, "count": int(value)} for key, value in reasons.most_common(18)]


def _top_funds(scan: pd.DataFrame) -> pd.DataFrame:
    arbitrage = scan[scan["signal"] == "arbitrage"]
    if arbitrage.empty:
        return pd.DataFrame()
    return (
        arbitrage.groupby(["fund_code", "fund_name"], dropna=False)
        .agg(
            signal_days=("trade_date", "nunique"),
            signals=("trade_date", "count"),
            avg_net_edge_bp=("net_edge_bp", "mean"),
            max_net_edge_bp=("net_edge_bp", "max"),
            avg_premium_bp=("premium_bp", "mean"),
        )
        .reset_index()
        .sort_values(["signals", "avg_net_edge_bp"], ascending=[False, False])
        .head(30)
    )


def _cost_breakdown(latest: pd.DataFrame) -> pd.DataFrame:
    if latest.empty:
        return pd.DataFrame()
    cols = [
        "etf_leg_cost_bp",
        "basket_leg_cost_bp",
        "cash_substitution_cost_bp",
        "fx_cost_bp",
        "impact_cost_bp",
        "net_edge_bp",
    ]
    for col in cols:
        if col not in latest.columns:
            latest[col] = float("nan")
    return (
        latest.groupby("signal", dropna=False)
        .agg(
            rows=("fund_code", "count"),
            etf_leg_cost_bp=("etf_leg_cost_bp", "mean"),
            basket_leg_cost_bp=("basket_leg_cost_bp", "mean"),
            cash_substitution_cost_bp=("cash_substitution_cost_bp", "mean"),
            fx_cost_bp=("fx_cost_bp", "mean"),
            impact_cost_bp=("impact_cost_bp", "mean"),
            net_edge_bp=("net_edge_bp", "mean"),
        )
        .reset_index()
        .sort_values("rows", ascending=False)
    )


def _detail_payload(detail_path: Path, latest_date: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    if not detail_path.exists():
        return {}, [], []

    required = [
        "trade_date",
        "fund_code",
        "fund_name",
        "component_code",
        "component_name",
        "component_weight",
        "value_source",
        "is_suspended",
        "is_cash_substitute",
        "actual_cash_substitution",
        "cash_substitution_value",
        "cash_substitution_ratio",
    ]
    detail = pd.read_parquet(detail_path, columns=required)
    latest_detail = detail[detail["trade_date"].astype(str) == latest_date].copy()
    if latest_detail.empty:
        return {"rows": int(len(detail)), "latest_rows": 0}, [], []

    missing_price = latest_detail["value_source"].astype(str).eq("missing")
    summary = {
        "rows": int(len(detail)),
        "latest_rows": int(len(latest_detail)),
        "latest_suspended": _bool_sum(latest_detail["is_suspended"]),
        "latest_cash_required": _bool_sum(latest_detail["is_cash_substitute"]),
        "latest_actual_cash": _bool_sum(latest_detail["actual_cash_substitution"]),
        "latest_missing_price": int(missing_price.sum()),
        "latest_cash_substitution_value": _safe_number(latest_detail["cash_substitution_value"].sum(), 2),
    }

    risk = latest_detail[
        latest_detail["is_suspended"].fillna(False).astype(bool)
        | latest_detail["actual_cash_substitution"].fillna(False).astype(bool)
        | missing_price
    ].copy()
    if not risk.empty:
        risk["risk_sort"] = (
            risk["is_suspended"].fillna(False).astype(int) * 3
            + risk["actual_cash_substitution"].fillna(False).astype(int) * 2
            + risk["value_source"].astype(str).eq("missing").astype(int)
        )
        risk["component_weight_abs"] = pd.to_numeric(risk["component_weight"], errors="coerce").abs().fillna(0)
        risk = risk.sort_values(["risk_sort", "component_weight_abs", "cash_substitution_value"], ascending=False)

    cash = latest_detail[latest_detail["actual_cash_substitution"].fillna(False).astype(bool)].copy()
    if cash.empty:
        cash_by_fund = pd.DataFrame()
    else:
        cash_by_fund = (
            cash.groupby(["fund_code", "fund_name"], dropna=False)
            .agg(
                cash_components=("component_code", "count"),
                cash_substitution_value=("cash_substitution_value", "sum"),
                cash_substitution_ratio=("cash_substitution_ratio", "max"),
            )
            .reset_index()
            .sort_values(["cash_substitution_ratio", "cash_components"], ascending=False)
            .head(40)
        )

    detail_cols = [
        "fund_code",
        "fund_name",
        "component_code",
        "component_name",
        "value_source",
        "component_weight",
        "is_suspended",
        "is_cash_substitute",
        "actual_cash_substitution",
        "cash_substitution_value",
        "cash_substitution_ratio",
    ]
    cash_cols = ["fund_code", "fund_name", "cash_components", "cash_substitution_value", "cash_substitution_ratio"]
    return summary, _records(risk, detail_cols, limit=300), _records(cash_by_fund, cash_cols)


def build_payload(output_dir: Path) -> dict[str, Any]:
    scan_path = output_dir / "etf_premium_scan.parquet"
    detail_path = output_dir / "etf_constituent_risk.parquet"
    if not scan_path.exists():
        raise FileNotFoundError(scan_path)

    scan = pd.read_parquet(scan_path)
    if scan.empty:
        raise ValueError(f"{scan_path} 是空表")

    scan["trade_date"] = scan["trade_date"].astype(str)
    latest_date = str(scan["trade_date"].max())
    latest = scan[scan["trade_date"] == latest_date].copy()
    latest = latest.sort_values(["signal", "net_edge_bp"], ascending=[True, False])
    latest_all = latest.sort_values("net_edge_bp", ascending=False)
    latest_arbitrage = latest_all[latest_all["signal"] == "arbitrage"]
    latest_watch = latest_all[latest_all["signal"] == "watch"]
    latest_blocked = latest_all[latest_all["signal"] == "blocked"]

    signal_counts = {key: int((scan["signal"] == key).sum()) for key in SIGNAL_ORDER}
    latest_signal_counts = {key: int((latest["signal"] == key).sum()) for key in SIGNAL_ORDER}
    self_calc_rate = _ratio(scan["self_calc_possible"].sum(), len(scan))
    latest_self_calc_rate = _ratio(latest["self_calc_possible"].sum(), len(latest))
    detail_summary, component_risk, cash_by_fund = _detail_payload(detail_path, latest_date)

    table_cols = [
        "trade_date",
        "fund_code",
        "fund_name",
        "direction",
        "premium_bp",
        "premium_zscore",
        "cash_substitution_ratio",
        "impact_cost_bp",
        "net_edge_bp",
        "iopv_rel_diff",
        "iopv_reconciliation_status",
        "cash_component_overlap_risk",
        "signal",
        "risk_level",
        "block_reason",
    ]
    cost_cols = [
        "signal",
        "rows",
        "etf_leg_cost_bp",
        "basket_leg_cost_bp",
        "cash_substitution_cost_bp",
        "fx_cost_bp",
        "impact_cost_bp",
        "net_edge_bp",
    ]
    return {
        "meta": {
            "generated_from": str(output_dir),
            "date_min": str(scan["trade_date"].min()),
            "date_max": latest_date,
            "date_count": int(scan["trade_date"].nunique()),
            "rows": int(len(scan)),
            "latest_rows": int(len(latest)),
            "signals": signal_counts,
            "latest_signals": latest_signal_counts,
            "self_calc_possible": int(scan["self_calc_possible"].sum()),
            "self_calc_rate": _safe_number((self_calc_rate or 0) * 100, 2),
            "latest_self_calc_rate": _safe_number((latest_self_calc_rate or 0) * 100, 2),
            "zscore_nonnull": int(scan["premium_zscore"].notna().sum()),
            "detail": detail_summary,
        },
        "backtest": _backtest_metrics(scan),
        "dateSummary": _records(
            _date_summary(scan),
            [
                "trade_date",
                "arbitrage",
                "watch",
                "blocked",
                "rows",
                "self_calc_rate",
                "avg_premium_bp",
                "avg_net_edge_bp",
                "median_cash_substitution_ratio",
            ],
        ),
        "blockReasons": _block_reasons(scan),
        "topFunds": _records(
            _top_funds(scan),
            [
                "fund_code",
                "fund_name",
                "signal_days",
                "signals",
                "avg_net_edge_bp",
                "max_net_edge_bp",
                "avg_premium_bp",
            ],
        ),
        "costBreakdown": _records(_cost_breakdown(latest), cost_cols),
        "topImpact": _records(latest_all.sort_values("impact_cost_bp", ascending=False), table_cols, limit=80),
        "componentRisk": component_risk,
        "cashByFund": cash_by_fund,
        "latestArbitrage": _records(latest_arbitrage, table_cols, limit=120),
        "latestWatch": _records(latest_watch, table_cols, limit=120),
        "latestBlocked": _records(latest_blocked, table_cols, limit=120),
        "latestRows": _records(latest_all, table_cols),
    }


HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ETF 折溢价套利扫描</title>
  <style>
    :root {
      --bg: #f6f8fb;
      --panel: #ffffff;
      --ink: #172033;
      --muted: #647084;
      --line: #d8dee9;
      --green: #14845f;
      --red: #c24135;
      --amber: #b66a00;
      --blue: #2463a6;
      --cyan: #087c8f;
      --shadow: 0 1px 2px rgba(16, 24, 40, 0.08);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
      letter-spacing: 0;
    }
    header {
      background: #ffffff;
      border-bottom: 1px solid var(--line);
      padding: 16px 24px 14px;
      position: sticky;
      top: 0;
      z-index: 10;
    }
    h1 { margin: 0; font-size: 22px; font-weight: 750; }
    h2 { margin: 0 0 10px; font-size: 15px; }
    .sub { color: var(--muted); margin-top: 4px; font-size: 13px; }
    main { max-width: 1520px; margin: 0 auto; padding: 18px 20px 28px; }
    .metrics {
      display: grid;
      grid-template-columns: repeat(6, minmax(150px, 1fr));
      gap: 10px;
      margin-bottom: 14px;
    }
    .metric, .panel {
      background: var(--panel);
      border: 1px solid var(--line);
      box-shadow: var(--shadow);
      border-radius: 8px;
    }
    .metric { padding: 12px 14px; min-height: 78px; }
    .metric .label { color: var(--muted); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .metric .value { margin-top: 8px; font-size: 23px; font-weight: 750; font-variant-numeric: tabular-nums; }
    .metric .note { color: var(--muted); margin-top: 2px; font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .grid {
      display: grid;
      grid-template-columns: minmax(0, 1.25fr) minmax(380px, 0.75fr);
      gap: 14px;
      align-items: start;
    }
    .panel { padding: 14px; margin-bottom: 14px; overflow: hidden; }
    .toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
    input, select {
      height: 34px;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 0 10px;
      background: #fff;
      color: var(--ink);
      min-width: 160px;
    }
    .chart { width: 100%; min-height: 250px; }
    svg { width: 100%; height: auto; display: block; }
    .legend { display: flex; gap: 12px; color: var(--muted); font-size: 12px; margin-top: 8px; flex-wrap: wrap; }
    .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; margin-right: 5px; }
    table { width: 100%; border-collapse: collapse; table-layout: fixed; }
    th, td {
      padding: 8px 8px;
      border-bottom: 1px solid #edf0f5;
      text-align: left;
      vertical-align: top;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    th { color: var(--muted); font-size: 12px; font-weight: 650; background: #fbfcfe; position: sticky; top: 0; }
    td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
    .table-wrap { max-height: 520px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; }
    .small-wrap { max-height: 330px; }
    .tag {
      display: inline-block;
      min-width: 72px;
      text-align: center;
      padding: 2px 6px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 650;
    }
    .tag.arbitrage { background: #e6f5ef; color: var(--green); }
    .tag.watch { background: #fff2dc; color: var(--amber); }
    .tag.blocked { background: #fae9e7; color: var(--red); }
    .tag.low { background: #e7f5f0; color: var(--green); }
    .tag.medium { background: #fff2dc; color: var(--amber); }
    .tag.high { background: #fae9e7; color: var(--red); }
    .reason { color: var(--muted); font-size: 12px; }
    .section-title { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
    .section-title span { color: var(--muted); font-size: 12px; font-weight: 400; }
    @media (max-width: 1100px) {
      .metrics { grid-template-columns: repeat(2, minmax(150px, 1fr)); }
      .grid { grid-template-columns: 1fr; }
      header { position: static; }
    }
  </style>
</head>
<body>
  <header>
    <h1>ETF 折溢价套利扫描</h1>
    <div class="sub" id="subtitle"></div>
  </header>
  <main>
    <section class="metrics" id="metrics"></section>
    <section class="grid">
      <div>
        <section class="panel">
          <div class="section-title">
            <h2>20 日信号分布</h2>
            <span>按交易日统计 arbitrage / watch / blocked</span>
          </div>
          <div class="chart" id="signalChart"></div>
          <div class="legend">
            <span><i class="dot" style="background:var(--green)"></i>arbitrage</span>
            <span><i class="dot" style="background:var(--amber)"></i>watch</span>
            <span><i class="dot" style="background:var(--red)"></i>blocked</span>
          </div>
        </section>
        <section class="panel">
          <div class="section-title">
            <h2>最新横截面扫描</h2>
            <span id="latestCount"></span>
          </div>
          <div class="toolbar">
            <input id="search" placeholder="搜索 ETF 代码或名称" />
            <select id="signalFilter">
              <option value="arbitrage">套利信号</option>
              <option value="watch">观察名单</option>
              <option value="blocked">阻断</option>
              <option value="all">全部</option>
            </select>
          </div>
          <div class="table-wrap">
            <table id="latestTable"></table>
          </div>
        </section>
        <section class="panel">
          <div class="section-title">
            <h2>成分券停牌 / 现金替代</h2>
            <span>展示最新交易日高风险明细</span>
          </div>
          <div class="table-wrap">
            <table id="componentTable"></table>
          </div>
        </section>
      </div>
      <div>
        <section class="panel">
          <h2>阻断原因</h2>
          <div class="chart" id="reasonChart"></div>
        </section>
        <section class="panel">
          <h2>最新冲击成本均值</h2>
          <div class="table-wrap small-wrap">
            <table id="costTable"></table>
          </div>
        </section>
        <section class="panel">
          <h2>高频套利标的</h2>
          <div class="table-wrap small-wrap">
            <table id="fundTable"></table>
          </div>
        </section>
        <section class="panel">
          <h2>现金替代占比最高</h2>
          <div class="table-wrap small-wrap">
            <table id="cashTable"></table>
          </div>
        </section>
      </div>
    </section>
  </main>
  <script id="payload" type="application/json">__PAYLOAD__</script>
  <script>
    const data = JSON.parse(document.getElementById("payload").textContent);
    const fmt = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
    const intFmt = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 });
    const isNum = (v) => typeof v === "number" && Number.isFinite(v);
    const num = (v) => isNum(v) ? fmt.format(v) : "-";
    const integer = (v) => isNum(v) ? intFmt.format(v) : (v == null ? "-" : intFmt.format(Number(v)));
    const bp = (v) => isNum(v) ? fmt.format(v) : "-";
    const pct = (v) => isNum(v) ? fmt.format(v) + "%" : "-";
    const pctRatio = (v) => isNum(v) ? fmt.format(v * 100) + "%" : "-";
    const esc = (v) => String(v ?? "").replace(/[&<>"']/g, s => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[s]));

    document.getElementById("subtitle").textContent =
      `${data.meta.date_min} 至 ${data.meta.date_max} · ${integer(data.meta.rows)} 条扫描记录 · ${data.meta.generated_from}`;

    function metric(label, value, note) {
      return `<div class="metric"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div><div class="note">${esc(note || "")}</div></div>`;
    }

    const signals = data.meta.signals || {};
    const latestSignals = data.meta.latest_signals || {};
    const detail = data.meta.detail || {};
    document.getElementById("metrics").innerHTML = [
      metric("交易日", integer(data.meta.date_count), `${data.meta.date_min} - ${data.meta.date_max}`),
      metric("最新 ETF 样本", integer(data.meta.latest_rows), `总记录 ${integer(data.meta.rows)}`),
      metric("最新套利信号", integer(latestSignals.arbitrage || 0), `20 日累计 ${integer(signals.arbitrage || 0)}`),
      metric("最新观察 / 阻断", `${integer(latestSignals.watch || 0)} / ${integer(latestSignals.blocked || 0)}`, "watch / blocked"),
      metric("自算 IOPV 覆盖", pct(data.meta.latest_self_calc_rate), `全样本 ${pct(data.meta.self_calc_rate)}`),
      metric("回测收敛胜率", pct(data.backtest.win_rate), `${integer(data.backtest.evaluated_signals)} 个信号`),
      metric("最新停牌成分", integer(detail.latest_suspended || 0), `缺价 ${integer(detail.latest_missing_price || 0)}`),
      metric("最新现金替代", integer(detail.latest_actual_cash || 0), `要求替代 ${integer(detail.latest_cash_required || 0)}`),
      metric("平均收敛", bp(data.backtest.avg_convergence_bp), "bp"),
      metric("平均净边际", bp(data.backtest.avg_net_edge_bp), "bp"),
      metric("最新成分明细", integer(detail.latest_rows || 0), `总明细 ${integer(detail.rows || 0)}`),
      metric("现金替代金额", integer(detail.latest_cash_substitution_value || 0), "最新交易日汇总")
    ].join("");

    function renderStackedBars(el, rows) {
      rows = rows || [];
      if (!rows.length) { el.innerHTML = "<div class='reason'>无数据</div>"; return; }
      const width = 980, height = 260, pad = { l: 34, r: 12, t: 12, b: 46 };
      const max = Math.max(...rows.map(r => r.rows || 1));
      const barW = (width - pad.l - pad.r) / rows.length * 0.72;
      const gap = (width - pad.l - pad.r) / rows.length;
      const colors = { arbitrage: "#14845f", watch: "#b66a00", blocked: "#c24135" };
      let svg = `<svg viewBox="0 0 ${width} ${height}" role="img">`;
      rows.forEach((r, i) => {
        let y = height - pad.b;
        ["blocked", "watch", "arbitrage"].forEach(k => {
          const h = (r[k] || 0) / max * (height - pad.t - pad.b);
          y -= h;
          svg += `<rect x="${pad.l + i * gap}" y="${y}" width="${barW}" height="${Math.max(h, 0)}" fill="${colors[k]}"><title>${r.trade_date} ${k}: ${r[k] || 0}</title></rect>`;
        });
        if (i % 2 === 0) svg += `<text x="${pad.l + i * gap + barW / 2}" y="${height - 18}" text-anchor="middle" font-size="10" fill="#647084">${String(r.trade_date).slice(5)}</text>`;
      });
      svg += `<line x1="${pad.l}" y1="${height - pad.b}" x2="${width - pad.r}" y2="${height - pad.b}" stroke="#d8dee9"/>`;
      svg += `</svg>`;
      el.innerHTML = svg;
    }

    function renderReasons(el, rows) {
      rows = rows || [];
      if (!rows.length) { el.innerHTML = "<div class='reason'>无数据</div>"; return; }
      const width = 560, height = Math.max(230, rows.length * 24 + 20);
      const max = Math.max(...rows.map(r => r.count || 1));
      let svg = `<svg viewBox="0 0 ${width} ${height}" role="img">`;
      rows.forEach((r, i) => {
        const y = 16 + i * 24;
        const w = (r.count || 0) / max * 250;
        svg += `<text x="0" y="${y}" font-size="11" fill="#172033">${esc(r.reason).slice(0, 34)}</text>`;
        svg += `<rect x="260" y="${y - 10}" width="${w}" height="12" fill="#2463a6"></rect>`;
        svg += `<text x="${268 + w}" y="${y}" font-size="11" fill="#647084">${integer(r.count)}</text>`;
      });
      svg += `</svg>`;
      el.innerHTML = svg;
    }

    function table(el, rows, columns) {
      rows = rows || [];
      if (!rows.length) {
        el.innerHTML = "<tbody><tr><td>无数据</td></tr></tbody>";
        return;
      }
      const heads = columns.map(c => `<th class="${c.num ? "num" : ""}" style="${c.width ? `width:${c.width}` : ""}">${esc(c.title)}</th>`).join("");
      const body = rows.map(r => `<tr>${columns.map(c => {
        const raw = r[c.key];
        const value = c.render ? c.render(raw, r) : esc(raw);
        return `<td class="${c.num ? "num" : ""}" title="${esc(raw)}">${value}</td>`;
      }).join("")}</tr>`).join("");
      el.innerHTML = `<thead><tr>${heads}</tr></thead><tbody>${body}</tbody>`;
    }

    const latestColumns = [
      { key: "fund_code", title: "代码", width: "92px" },
      { key: "fund_name", title: "名称" },
      { key: "direction", title: "方向", width: "118px" },
      { key: "premium_bp", title: "折溢价bp", num: true, width: "90px", render: bp },
      { key: "premium_zscore", title: "z-score", num: true, width: "82px", render: bp },
      { key: "cash_substitution_ratio", title: "现金替代", num: true, width: "88px", render: pctRatio },
      { key: "impact_cost_bp", title: "成本bp", num: true, width: "82px", render: bp },
      { key: "net_edge_bp", title: "净边际bp", num: true, width: "88px", render: bp },
      { key: "iopv_rel_diff", title: "IOPV偏离", num: true, width: "88px", render: pctRatio },
      { key: "iopv_reconciliation_status", title: "IOPV复核", width: "94px" },
      { key: "cash_component_overlap_risk", title: "现金重叠", width: "78px", render: v => v ? "是" : "否" },
      { key: "signal", title: "信号", width: "92px", render: v => `<span class="tag ${esc(v)}">${esc(v)}</span>` },
      { key: "block_reason", title: "原因", render: v => `<span class="reason">${esc(v)}</span>` }
    ];

    function updateLatestTable() {
      const q = document.getElementById("search").value.trim().toLowerCase();
      const f = document.getElementById("signalFilter").value;
      const source = data.latestRows || [];
      const rows = source
        .filter(r => (f === "all" || r.signal === f) && (!q || `${r.fund_code} ${r.fund_name}`.toLowerCase().includes(q)))
        .slice(0, 180);
      document.getElementById("latestCount").textContent = `当前显示 ${integer(rows.length)} / 最新 ${integer(source.length)}`;
      table(document.getElementById("latestTable"), rows, latestColumns);
    }

    table(document.getElementById("fundTable"), data.topFunds, [
      { key: "fund_code", title: "代码", width: "92px" },
      { key: "fund_name", title: "名称" },
      { key: "signal_days", title: "天数", num: true, width: "52px", render: integer },
      { key: "signals", title: "次数", num: true, width: "52px", render: integer },
      { key: "avg_net_edge_bp", title: "均值bp", num: true, width: "72px", render: bp },
      { key: "max_net_edge_bp", title: "最大bp", num: true, width: "72px", render: bp }
    ]);

    table(document.getElementById("costTable"), data.costBreakdown, [
      { key: "signal", title: "信号", width: "86px", render: v => `<span class="tag ${esc(v)}">${esc(v)}</span>` },
      { key: "rows", title: "数量", num: true, width: "58px", render: integer },
      { key: "etf_leg_cost_bp", title: "ETF腿", num: true, render: bp },
      { key: "basket_leg_cost_bp", title: "篮子腿", num: true, render: bp },
      { key: "cash_substitution_cost_bp", title: "现金替代", num: true, render: bp },
      { key: "impact_cost_bp", title: "总成本", num: true, render: bp }
    ]);

    table(document.getElementById("componentTable"), data.componentRisk, [
      { key: "fund_code", title: "ETF", width: "92px" },
      { key: "fund_name", title: "ETF名称" },
      { key: "component_code", title: "成分券", width: "92px" },
      { key: "component_name", title: "成分名称" },
      { key: "value_source", title: "估值来源", width: "135px" },
      { key: "component_weight", title: "权重", num: true, width: "70px", render: pctRatio },
      { key: "is_suspended", title: "停牌", width: "58px", render: v => v ? "是" : "否" },
      { key: "actual_cash_substitution", title: "现金替代", width: "78px", render: v => v ? "是" : "否" },
      { key: "cash_substitution_value", title: "替代金额", num: true, width: "88px", render: integer },
      { key: "cash_substitution_ratio", title: "替代占比", num: true, width: "88px", render: pctRatio }
    ]);

    table(document.getElementById("cashTable"), data.cashByFund, [
      { key: "fund_code", title: "代码", width: "92px" },
      { key: "fund_name", title: "名称" },
      { key: "cash_components", title: "成分数", num: true, width: "64px", render: integer },
      { key: "cash_substitution_value", title: "替代金额", num: true, width: "86px", render: integer },
      { key: "cash_substitution_ratio", title: "占比", num: true, width: "70px", render: pctRatio }
    ]);

    renderStackedBars(document.getElementById("signalChart"), data.dateSummary);
    renderReasons(document.getElementById("reasonChart"), data.blockReasons);
    updateLatestTable();
    document.getElementById("search").addEventListener("input", updateLatestTable);
    document.getElementById("signalFilter").addEventListener("change", updateLatestTable);
  </script>
</body>
</html>
"""


def _default_output_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "etf-premium-scan-output"


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 ETF 折溢价扫描 HTML 仪表盘")
    parser.add_argument("--output-dir", default=None, help="结果目录；默认读取 ETF/etf-premium-scan-output")
    parser.add_argument("--html", default=None)
    args = parser.parse_args()

    output_dir = Path(args.output_dir) if args.output_dir else _default_output_dir()
    html_path = Path(args.html) if args.html else output_dir / "dashboard.html"
    payload = build_payload(output_dir)
    payload_text = json.dumps(payload, ensure_ascii=False, allow_nan=False).replace("</", "<\\/")
    html = HTML_TEMPLATE.replace("__PAYLOAD__", payload_text)
    html_path.write_text(html, encoding="utf-8")
    print(f"wrote {html_path}")


if __name__ == "__main__":
    main()
