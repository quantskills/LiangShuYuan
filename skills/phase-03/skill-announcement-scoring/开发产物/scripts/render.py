# -*- coding: utf-8 -*-
"""公告打分 HTML 看板渲染（零外部依赖、内联 CSS，涨红跌绿符合 A 股习惯）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


def _pill(direction: str, color: str) -> str:
    return "<span class='pill' style='color:%s'>%s</span>" % (color, direction)


def render_html(result: pd.DataFrame, summary: dict[str, Any], path: Path) -> None:
    pos = result[result["result_value"] > 0].sort_values("result_value", ascending=False).head(15)
    neg = result[result["result_value"] < 0].sort_values("result_value").head(15)

    def _rows(df: pd.DataFrame) -> str:
        out = []
        for r in df.itertuples():
            color = "#e05252" if r.result_value > 0 else "#2fbf71"  # 涨红跌绿
            out.append(
                "<tr><td>%s</td><td>%s</td><td class='t'>%s</td>"
                "<td style='color:%s;font-weight:700'>%+d</td><td>%s</td></tr>"
                % (r.target_id, r.name, r.title[:40], color, r.result_value, r.direction)
            )
        return "".join(out)

    dirs = summary.get("directions", {}) or {}
    pills = "".join(
        _pill(k, {"利好": "#e05252", "利空": "#2fbf71", "中性": "#9fb0d0"}.get(k, "#9fb0d0"))
        + "<span class='cnt'>%d</span>" % v
        for k, v in dirs.items()
    )

    html = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<title>公告利好利空打分</title>
<style>
body{font-family:Segoe UI,Arial,sans-serif;background:#0b1220;color:#e8eefc;margin:24px}
.card{background:#121a2b;border:1px solid #243152;border-radius:12px;padding:16px;margin:12px 0}
.muted{color:#9fb0d0} .stat{display:flex;gap:12px;flex-wrap:wrap;align-items:center}
.pill{background:#1a243b;border:1px solid #2b3b63;border-radius:999px;padding:6px 12px}
.cnt{font-size:14px;margin-right:12px}
table{width:100%%;border-collapse:collapse;font-size:13px}
th,td{border-bottom:1px solid #243152;padding:8px;text-align:left} th{color:#9fb0d0}
.t{max-width:360px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
</style></head><body>
<h1>公告利好利空打分</h1>
<p class="muted">公告数 %d · 平均分 %s · 版本 %s</p>
<div class="card"><h2>方向分布</h2><div class="stat">%s</div></div>
<div class="card"><h2>利好榜 Top15</h2>
<table><thead><tr><th>代码</th><th>名称</th><th>公告标题</th><th>分数</th><th>方向</th></tr></thead>
<tbody>%s</tbody></table></div>
<div class="card"><h2>利空榜 Top15</h2>
<table><thead><tr><th>代码</th><th>名称</th><th>公告标题</th><th>分数</th><th>方向</th></tr></thead>
<tbody>%s</tbody></table></div>
</body></html>""" % (
        summary.get("n_announcements"), summary.get("mean_score"), summary.get("data_version"),
        pills, _rows(pos), _rows(neg),
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
