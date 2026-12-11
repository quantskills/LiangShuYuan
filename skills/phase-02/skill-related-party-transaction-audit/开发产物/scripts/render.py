# -*- coding: utf-8 -*-
"""关联交易审计 HTML 看板（正式接口口径）。"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from risk import DATA_VERSION

RISK_LABELS = {"high": "高风险", "medium": "中风险", "low": "低风险"}


def risk_display_label(risk_level: str, risk_flags: str) -> str:
    base = RISK_LABELS.get(risk_level, risk_level)
    flags = str(risk_flags or "")
    tags = []
    if "is_control" in flags or "control_relation" in flags:
        tags.append("控制/控股")
    if "credit_like" in flags:
        tags.append("担保授信类")
    if "amount_missing" in flags:
        tags.append("金额缺失")
    return base if not tags else f"{base}·{'/'.join(tags)}"


def render_html(result: pd.DataFrame, summary: dict, path: Path) -> None:
    show = result.copy()
    show["_ord"] = show["risk_level"].map({"high": 0, "medium": 1, "low": 2}).fillna(9)
    show["_amt"] = pd.to_numeric(show["amount_yuan"], errors="coerce").fillna(0)
    show = show.sort_values(["_ord", "_amt"], ascending=[True, False]).head(50)
    rows = []
    for _, r in show.iterrows():
        risk_zh = risk_display_label(r["risk_level"], r["risk_flags"])
        amt_wan = r["amount_wan"]
        amt_txt = f"{float(amt_wan):,.2f}" if pd.notna(amt_wan) else "—"
        intro = str(r.get("introduction") or "")[:80]
        rows.append(
            f"<tr><td class='{r['risk_level']}'>{risk_zh}</td>"
            f"<td>{r['symbol']}</td><td>{r['name']}</td><td>{r['info_date']}</td>"
            f"<td>{r['party_name']}</td><td>{r['relation']}</td>"
            f"<td>{r['is_control']}</td><td>{amt_txt}</td>"
            f"<td>{r['trading_method']}</td><td title='{intro}'>{r['risk_flags']}</td></tr>"
        )
    risk_raw = summary.get("risk_counts", {}) or {}
    pills = "".join(
        f"<div class='pill'>{RISK_LABELS.get(k, k)}：{v}</div>" for k, v in risk_raw.items()
    )
    extra = "".join(
        f"<div class='pill'>{k}：{summary.get(k)}</div>"
        for k in ("n_is_control", "n_control_relation", "n_amount_missing")
        if summary.get(k) is not None
    )
    rel_top = summary.get("top_relations", {}) or {}
    rel_pills = "".join(f"<div class='pill'>{k}：{v}</div>" for k, v in list(rel_top.items())[:6])
    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<title>关联交易审计看板</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#0b1220;color:#e8eefc;margin:24px}}
h1,h2{{margin:0 0 12px}} .muted{{color:#9fb0d0}}
.card{{background:#121a2b;border:1px solid #243152;border-radius:12px;padding:16px;margin:12px 0}}
.stat{{display:flex;gap:12px;flex-wrap:wrap}} .pill{{background:#1a243b;border:1px solid #2b3b63;border-radius:999px;padding:8px 12px}}
table{{width:100%;border-collapse:collapse;font-size:12px}}
th,td{{border-bottom:1px solid #243152;padding:7px;text-align:left;vertical-align:top}}
th{{color:#9fb0d0}} .high{{color:#ff7b7b}} .medium{{color:#ffd27a}} .low{{color:#7dffa3}}
</style></head><body>
<h1>关联交易审计看板</h1>
<p class="muted">接口 get_stock_rela_party_trans · 记录 {summary.get('n_records')} · 股票 {summary.get('n_symbols')} · {DATA_VERSION}</p>
<p class="muted">金额：源字段为万元；分级按人民币元（×10000）</p>
<div class="card"><h2>风险分布</h2>
<div class="stat">{pills}{extra}</div>
<p class="muted">内部码：{json.dumps(risk_raw, ensure_ascii=False)}</p>
</div>
<div class="card"><h2>关系分布（Top）</h2>
<div class="stat">{rel_pills}</div></div>
<div class="card"><h2>高关注样本（最多50）</h2>
<table><thead><tr>
<th>风险</th><th>代码</th><th>简称</th><th>公告日</th><th>关联方</th><th>关系</th><th>控制</th><th>金额(万元)</th><th>交易方式</th><th>标志</th>
</tr></thead>
<tbody>{''.join(rows) if rows else '<tr><td colspan="10">无关联交易记录</td></tr>'}</tbody></table></div>
<p class="muted">正式口径：PandaData.get_stock_rela_party_trans。不再使用重大合同回退。</p>
</body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
