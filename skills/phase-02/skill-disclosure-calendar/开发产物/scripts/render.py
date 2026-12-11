# -*- coding: utf-8 -*-
"""披露日历 HTML 看板（零外部依赖）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from calendar_logic import (
    CONSISTENCY_LABELS,
    DATA_VERSION,
    DISCLOSURE_LABELS,
    RESULT_LABELS,
)


def _zh_counts(raw: dict, mapping: dict) -> dict:
    return {mapping.get(k, k): int(v) for k, v in (raw or {}).items()}


def render_html(result: pd.DataFrame, summary: dict[str, Any], path: Path) -> None:
    """渲染暗色 HTML 看板；需关注 + 经营计划观察样本分表展示。"""
    attn = result[result["result_value"].eq("attention")].head(30)
    watch_plan = result[
        result["result_value"].eq("watch") & result["consistency_status"].eq("plan_deviation")
    ].head(20)

    def _rows(df: pd.DataFrame) -> str:
        rows = []
        for _, r in df.iterrows():
            rows.append(
                "<tr>"
                f"<td>{r['symbol']}</td><td>{r['name']}</td><td>{r['end_date']}</td>"
                f"<td>{DISCLOSURE_LABELS.get(r['disclosure_status'], r['disclosure_status'])}</td>"
                f"<td>{r.get('forecast_type') or '—'}</td>"
                f"<td>{CONSISTENCY_LABELS.get(r['consistency_status'], r['consistency_status'])}</td>"
                f"<td>{RESULT_LABELS.get(r['result_value'], r['result_value'])}</td>"
                "</tr>"
            )
        return "".join(rows)

    disc_zh = _zh_counts(summary.get("disclosure_status", {}), DISCLOSURE_LABELS)
    cons_zh = _zh_counts(summary.get("consistency_status", {}), CONSISTENCY_LABELS)
    result_zh = _zh_counts(summary.get("result_value", {}), RESULT_LABELS)
    attn_body = _rows(attn) if not attn.empty else '<tr><td colspan="7">暂无需关注样本</td></tr>'
    plan_body = _rows(watch_plan) if not watch_plan.empty else '<tr><td colspan="7">暂无经营计划偏离观察样本</td></tr>'

    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<title>披露日历与预告一致性看板</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#0b1220;color:#e8eefc;margin:24px}}
.card{{background:#121a2b;border:1px solid #243152;border-radius:12px;padding:16px;margin:12px 0}}
.muted{{color:#9fb0d0}} table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{border-bottom:1px solid #243152;padding:8px;text-align:left}} th{{color:#9fb0d0}}
.stat{{display:flex;gap:12px;flex-wrap:wrap}} .pill{{background:#1a243b;border:1px solid #2b3b63;border-radius:999px;padding:8px 12px}}
.note{{font-size:12px;color:#f59e0b;margin-top:8px}}
</style></head><body>
<h1>披露日历 & 预告一致性</h1>
<p class="muted">记录数 {summary.get('n_records')} · 股票数 {summary.get('n_symbols')} · 版本 {DATA_VERSION}</p>
<div class="card"><h2>披露状态</h2>
<div class="stat">{''.join(f'<div class="pill">{k}：{v}</div>' for k,v in disc_zh.items())}</div>
<p class="muted">内部码：{json.dumps(summary.get('disclosure_status', {}), ensure_ascii=False)}</p>
</div>
<div class="card"><h2>预告一致性</h2>
<div class="stat">{''.join(f'<div class="pill">{k}：{v}</div>' for k,v in cons_zh.items())}</div>
<p class="muted">内部码：{json.dumps(summary.get('consistency_status', {}), ensure_ascii=False)}</p>
<p class="note">口径：经营计划类预告标 plan_deviation/plan_within，不得与 earnings outside_range 混用。</p>
</div>
<div class="card"><h2>综合结论</h2>
<div class="stat">{''.join(f'<div class="pill">{k}：{v}</div>' for k,v in result_zh.items())}</div>
</div>
<div class="card"><h2>需关注样本（延期 / 预告偏离）</h2>
<table><thead><tr><th>代码</th><th>简称</th><th>报告期</th><th>披露状态</th><th>预告类型</th><th>一致性</th><th>综合</th></tr></thead>
<tbody>{attn_body}</tbody></table>
</div>
<div class="card"><h2>经营计划偏离观察（watch，非 attention）</h2>
<table><thead><tr><th>代码</th><th>简称</th><th>报告期</th><th>披露状态</th><th>预告类型</th><th>一致性</th><th>综合</th></tr></thead>
<tbody>{plan_body}</tbody></table>
</div>
</body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
