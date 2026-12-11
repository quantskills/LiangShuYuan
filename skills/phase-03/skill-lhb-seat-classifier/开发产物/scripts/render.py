# -*- coding: utf-8 -*-
"""HTML 渲染：席位识别看板 + 策略回测报告（自包含，不依赖 CDN）。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pandas as pd

import signal_logic as SL


def render_html(out: pd.DataFrame, path=None) -> str:
    """席位识别看板：机构/游资净买榜 + 席位画像。"""
    stocks = out[out["result_type"] == SL.RESULT_STOCK].copy() if not out.empty else out
    if stocks.empty:
        html = _shell("龙虎榜席位识别看板", "<div class='empty'>无数据</div>")
    else:
        stocks = stocks.sort_values("inst_net", ascending=False)
        rows = []
        for _, r in stocks.head(50).iterrows():
            sym = r["symbol"]
            nm = r.get("name") or ""
            inst = r["inst_net"] / 1e8
            hot = r["hotmoney_net"] / 1e8
            sig = r["signal_type"]
            top = r.get("top_hotmoney_seat") or "—"
            inst_cls = "pos" if inst > 0 else "neg"
            hot_cls = "pos" if hot > 0 else "neg"
            rows.append(
                f"<tr><td>{sym}</td><td>{nm}</td>"
                f"<td class='{inst_cls}'>{inst:+.2f}</td>"
                f"<td class='{hot_cls}'>{hot:+.2f}</td>"
                f"<td>{sig}</td><td>{top}</td></tr>"
            )
        body = f"""
        <p class="sub">按机构净买排序（单位：亿元）· 前 50 只</p>
        <table><thead><tr><th>代码</th><th>名称</th><th>机构净买</th><th>游资净买</th><th>信号</th><th>领衔游资</th></tr></thead>
        <tbody>{''.join(rows)}</tbody></table>"""
        html = _shell("龙虎榜席位识别看板", body)

    if path:
        from pathlib import Path
        Path(path).write_text(html, encoding="utf-8")
    return html


def render_backtest_html(result: dict, path=None) -> str:
    """策略回测报告：分组收益表格 + 超额 + IC。"""
    if not result or result.get("n", 0) == 0:
        html = _shell("席位策略回测报告", "<div class='empty'>无回测数据</div>")
    else:
        hd = result.get("holding_days", [1, 5, 10, 20])
        # 分组收益表
        g_rows = []
        for gname, stats in result.get("groups", {}).items():
            cells = [f"<td>{gname}</td>", f"<td>{stats['n']}</td>"]
            for h in hd:
                c = f"ret_{h}d"
                if c in stats:
                    s = stats[c]
                    t = s.get("t")
                    p = s.get("p")
                    star = "*" if (p is not None and p < 0.05) else ""
                    tstr = f"{t:.2f}{star}" if t is not None else "—"
                    cells.append(f"<td class='{'pos' if s['mean']>0 else 'neg'}'>{s['mean']*100:+.2f}%</td>"
                                 f"<td>{s['win_rate']*100:.1f}%</td>"
                                 f"<td>{tstr}</td>")
                else:
                    cells.append("<td>—</td><td>—</td><td>—</td>")
            g_rows.append("<tr>" + "".join(cells) + "</tr>")
        # 超额表
        ex_rows = []
        for gname, ex in result.get("excess", {}).items():
            cells = [f"<td>{gname}</td>"]
            for h in hd:
                v = ex.get(h)
                cells.append(f"<td class='{'pos' if v and v>0 else 'neg'}'>{v*100:+.2f}%</td>" if v is not None else "<td>—</td>")
            ex_rows.append("<tr>" + "".join(cells) + "</tr>")
        # IC 表
        ic_rows = []
        for factor, d in result.get("ic", {}).items():
            cells = [f"<td>{factor}</td>"]
            for h in hd:
                v = d.get(h)
                cells.append(f"<td class='{'pos' if v and v>0 else 'neg'}'>{v:+.3f}</td>" if v is not None else "<td>—</td>")
            ic_rows.append("<tr>" + "".join(cells) + "</tr>")

        hd_headers = "".join(f"<th>T+{h} 收益</th><th>T+{h} 胜率</th><th>T+{h} t值</th>" for h in hd)
        hd_ex = "".join(f"<th>T+{h} 超额</th>" for h in hd)
        hd_ic = "".join(f"<th>T+{h} IC</th>" for h in hd)

        body = f"""
        <p class="sub">样本 {result['n']} 股次 · 有信号 {result.get('n_signal', 0)} 股次</p>
        <p class="sub" style="color:#b0b0a8;">收益口径：T+1 开盘价买入 → T+h 收盘卖出（未扣交易成本）。t 值带 * 表示 p&lt;0.05 显著。</p>
        <h3>分组收益（均值 / 胜率 / t值）</h3>
        <table><thead><tr><th>分组</th><th>样本</th>{hd_headers}</tr></thead>
        <tbody>{''.join(g_rows)}</tbody></table>
        <h3>超额收益（vs 全榜基准）</h3>
        <table><thead><tr><th>分组</th>{hd_ex}</tr></thead>
        <tbody>{''.join(ex_rows)}</tbody></table>
        <h3>IC（因子值 vs 未来收益 秩相关）</h3>
        <table><thead><tr><th>因子</th>{hd_ic}</tr></thead>
        <tbody>{''.join(ic_rows)}</tbody></table>
        """
        html = _shell("席位策略回测报告", body)

    if path:
        from pathlib import Path
        Path(path).write_text(html, encoding="utf-8")
    return html


def _shell(title: str, body: str) -> str:
    updated = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  :root {{ --bg:#14161a; --card:#1d2026; --ink:#e8e8e3; --muted:#9a9a92;
         --line:#2a2d33; --accent:#e05252; --pos:#e05252; --neg:#2ea06e; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
         color:var(--ink); background:var(--bg); }}
  .wrap {{ max-width:1080px; margin:0 auto; padding:28px 24px; }}
  h1 {{ font-size:20px; margin:0 0 6px; }}
  h3 {{ font-size:15px; margin:26px 0 10px; padding-left:10px; border-left:3px solid var(--accent); }}
  .sub {{ color:var(--muted); font-size:13px; margin-bottom:18px; }}
  table {{ width:100%; border-collapse:collapse; background:var(--card); border-radius:8px; overflow:hidden; }}
  th {{ background:#262a31; text-align:left; padding:10px 12px; font-size:13px; color:#c8c8c0; }}
  td {{ padding:9px 12px; font-size:13px; border-top:1px solid var(--line); }}
  .pos {{ color:var(--pos); font-weight:600; }}
  .neg {{ color:var(--neg); font-weight:600; }}
  .empty {{ color:var(--muted); padding:40px; text-align:center; }}
</style>
</head>
<body><div class="wrap">
<h1>{title}</h1>
<div class="sub">更新于 {updated} · 涨红跌绿</div>
{body}
</div></body></html>"""
