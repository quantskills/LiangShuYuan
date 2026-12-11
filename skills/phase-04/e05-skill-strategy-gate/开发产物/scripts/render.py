# -*- coding: utf-8 -*-
"""策略放行协议 HTML 看板渲染（零外部依赖、内联 CSS）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

VERDICT_LABEL = {"pass": "放行", "reject": "拒绝", "insufficient": "证据不足"}
VERDICT_COLOR = {"pass": "#2fbf71", "reject": "#e05252", "insufficient": "#e6a23c"}
CASE_LABEL = {"defect": "缺陷", "edge": "边界缺陷", "normal": "正常", "fixed": "修复", "custom": "自定义"}


def render_html(result: pd.DataFrame, summary: dict[str, Any], path: Path) -> None:
    cards = []
    for r in result.itertuples():
        color = VERDICT_COLOR.get(r.verdict, "#9fb0d0")
        label = VERDICT_LABEL.get(r.verdict, r.verdict)
        case = CASE_LABEL.get(r.case_type, r.case_type)
        findings = json.loads(r.result_json)
        rule_blocks = "".join(
            "<div class='rule st-%s'>[%s] %s</div>" % (f["status"], f["check"], f["evidence"])
            for f in findings
        )
        cards.append(
            "<div class='card'>"
            "<div class='chead'><span class='cname'>%s</span>"
            "<span class='ctag'>%s</span>"
            "<span class='cverdict' style='color:%s'>%s</span></div>"
            "<div class='rules'>%s</div>"
            "</div>"
            % (r.target_id, case, color, label, rule_blocks)
        )

    pills = "".join(
        "<div class='pill'><b>%s</b> %s</div>" % (k, v)
        for k, v in summary.items()
        if k not in ("build_id", "n_cases", "data_version")
    )

    html = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<title>策略放行协议 · 门禁体检报告</title>
<style>
body{font-family:Segoe UI,Arial,sans-serif;background:#0b1220;color:#e8eefc;margin:24px}
.card{background:#121a2b;border:1px solid #243152;border-radius:12px;padding:16px;margin:12px 0}
.muted{color:#9fb0d0} .stat{display:flex;gap:12px;flex-wrap:wrap}
.pill{background:#1a243b;border:1px solid #2b3b63;border-radius:999px;padding:8px 12px}
.chead{display:flex;align-items:center;gap:12px;margin-bottom:10px}
.cname{font-size:16px;font-weight:600;flex:1}
.ctag{background:#1a243b;border:1px solid #2b3b63;border-radius:6px;padding:2px 8px;font-size:12px;color:#9fb0d0}
.cverdict{font-size:16px;font-weight:700}
.rules{margin-top:4px}
.rule{font-size:13px;color:#9fb0d0;margin:4px 0;padding:4px 8px;border-radius:6px;background:#0d1424}
.rule.st-reject{color:#ff9d9d;border-left:3px solid #e05252}
.rule.st-pass{color:#9fe6c0;border-left:3px solid #2fbf71}
.rule.st-insufficient{color:#f0d08a;border-left:3px solid #e6a23c}
</style></head><body>
<h1>策略放行协议 · 门禁体检报告</h1>
<p class="muted">案例数 %d · 版本 %s · 三态门禁（放行/拒绝/证据不足）</p>
<div class="card"><h2>冻结基线对照</h2><div class="stat">%s</div></div>
%s
</body></html>""" % (summary.get("n_cases"), summary.get("data_version"), pills, "".join(cards))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
