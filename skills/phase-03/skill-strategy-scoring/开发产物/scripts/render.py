# -*- coding: utf-8 -*-
"""策略打分 HTML 看板渲染（零外部依赖、内联 CSS）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd


def _dim_bars(dimensions: dict[str, float]) -> str:
    rows = []
    for k, v in dimensions.items():
        w = max(0.0, min(100.0, v))
        rows.append(
            "<div class='drow'><span class='dlab'>%s</span>"
            "<span class='dbar'><span class='dfill' style='width:%.0f%%'></span></span>"
            "<span class='dval'>%.1f</span></div>" % (k, w, v)
        )
    return "".join(rows)


def render_html(result: pd.DataFrame, summary: dict[str, Any], path: Path) -> None:
    cards = []
    for r in result.itertuples():
        dims = json.loads(r.result_json).get("dimensions", {})
        rating_color = {"A": "#2fbf71", "B": "#4a9ef5", "C": "#e6a23c", "D": "#e05252"}.get(
            r.rating, "#9fb0d0"
        )
        cards.append(
            "<div class='card'>"
            "<div class='chead'><span class='cname'>%s</span>"
            "<span class='cscore' style='color:%s'>%.1f / 100 · %s</span></div>"
            "%s"
            "<div class='cmuted'>t=%.2f · p=%.3f · n=%d · 胜率%.0f%% · 回撤%.0f%%</div>"
            "</div>"
            % (
                r.target_id, rating_color, r.result_value, r.rating,
                _dim_bars(dims),
                r.t_stat, r.p_value, r.n_samples, r.win_rate * 100, r.max_drawdown * 100,
            )
        )

    ratings = summary.get("ratings", {}) or {}
    rating_pills = "".join(
        "<div class='pill'>%s 级：%d</div>" % (k, v) for k, v in ratings.items()
    )

    html = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<title>策略体检报告</title>
<style>
body{font-family:Segoe UI,Arial,sans-serif;background:#0b1220;color:#e8eefc;margin:24px}
.card{background:#121a2b;border:1px solid #243152;border-radius:12px;padding:16px;margin:12px 0}
.muted{color:#9fb0d0} .stat{display:flex;gap:12px;flex-wrap:wrap}
.pill{background:#1a243b;border:1px solid #2b3b63;border-radius:999px;padding:8px 12px}
.chead{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}
.cname{font-size:16px;font-weight:600} .cscore{font-size:18px;font-weight:700}
.cmuted{color:#9fb0d0;font-size:12px;margin-top:10px}
.drow{display:flex;align-items:center;gap:8px;margin:6px 0}
.dlab{width:72px;font-size:12px;color:#9fb0d0;text-align:right}
.dbar{flex:1;height:10px;background:#1a243b;border-radius:999px;overflow:hidden}
.dfill{display:block;height:100%%;background:linear-gradient(90deg,#2f6bff,#4aa8ff);border-radius:999px}
.dval{width:36px;font-size:12px;text-align:right}
</style></head><body>
<h1>策略体检报告</h1>
<p class="muted">策略数 %d · 版本 %s</p>
<div class="card"><h2>评级分布</h2><div class="stat">%s</div></div>
%s
</body></html>""" % (summary.get("n_strategies"), summary.get("data_version"), rating_pills, "".join(cards))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
