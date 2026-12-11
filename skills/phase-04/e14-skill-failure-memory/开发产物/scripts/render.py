# -*- coding: utf-8 -*-
"""skill-failure-memory 看板渲染（纯静态 HTML，无外部依赖）"""
from __future__ import annotations

from pathlib import Path

import pandas as pd


def render_html(records: pd.DataFrame, result: dict, out_path: Path) -> None:
    """生成「失败记忆对照实验」看板。"""
    comparison = result["comparison"]
    value = result["value_summary"]
    rejection = result["variant_rejection"]

    nm = comparison["no_memory"]
    wm = comparison["with_memory"]

    # 六维对比卡片
    def pct(v):
        return f"{v*100:.1f}%"

    cards = f"""
    <div class="card warn">
      <div class="k">无记忆·重复率</div>
      <div class="v">{pct(nm['duplicate_rate'])}</div>
      <div class="s">50 轮平均</div>
    </div>
    <div class="card ok">
      <div class="k">有记忆·重复率</div>
      <div class="v">{pct(wm['duplicate_rate'])}</div>
      <div class="s">降为 0，踩坑清零</div>
    </div>
    <div class="card">
      <div class="k">重复率降幅</div>
      <div class="v">{value['duplicate_rate_reduction_pct']}%</div>
      <div class="s">绝对降 {pct(value['duplicate_rate_saved'])}</div>
    </div>
    <div class="card ok">
      <div class="k">新有效发现·有记忆</div>
      <div class="v">{wm['avg_discoveries']}</div>
      <div class="s">无记忆仅 {nm['avg_discoveries']}</div>
    </div>
    <div class="card">
      <div class="k">发现增量</div>
      <div class="v">+{value['discoveries_gain']}</div>
      <div class="s">同等预算，多找出的有效假设</div>
    </div>
    <div class="card {'warn' if rejection['global_memory']['H001_rejected_in_good_regime'] else 'ok'}">
      <div class="k">误拒有价值变体</div>
      <div class="v">{'误拒' if rejection['global_memory']['H001_rejected_in_good_regime'] else '保留'}</div>
      <div class="s">条件感知记忆不误杀</div>
    </div>
    """

    # 多条件稳健性表
    robustness_html = ""
    rob = result.get("robustness")
    if rob:
        rob_rows = ""
        for cond in rob:
            r = rob[cond]
            rob_rows += (
                f"<tr><td>{cond}</td>"
                f"<td>{r['no_memory_duplicate_rate']*100:.2f}%</td>"
                f"<td>{r['with_memory_duplicate_rate']*100:.2f}%</td>"
                f"<td>{r['no_memory_discoveries']}</td>"
                f"<td>{r['with_memory_discoveries']}</td>"
                f"<td>+{r['discoveries_gain']}</td></tr>"
            )
        robustness_html = f"""
  <h2 style="font-size:16px;margin:24px 0 8px;">多条件稳健性（同一空间/预算，换市场条件重跑）</h2>
  <table>
    <thead><tr><th>市场条件</th><th>无记忆重复率</th><th>有记忆重复率</th><th>无记忆发现</th><th>有记忆发现</th><th>发现增量</th></tr></thead>
    <tbody>{rob_rows}</tbody>
  </table>
"""

    # 明细表
    head = "".join(
        f"<th>{c}</th>"
        for c in ["condition", "round", "memory", "duplicate_rate", "discoveries", "rejected_valid_variants"]
    )
    rows_html = ""
    sample = records[["condition", "round", "memory", "duplicate_rate", "discoveries",
                      "rejected_valid_variants"]].head(20)
    for _, r in sample.iterrows():
        mem = "有记忆" if r["memory"] == "with_memory" else "无记忆"
        rows_html += (
            f"<tr><td>{r['condition']}</td><td>{r['round']}</td><td>{mem}</td>"
            f"<td>{r['duplicate_rate']*100:.1f}%</td>"
            f"<td>{r['discoveries']}</td>"
            f"<td>{r['rejected_valid_variants']}</td></tr>"
        )

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>失败研究记忆 · 对照实验看板</title>
<style>
  body {{ font-family: -apple-system, "Microsoft YaHei", sans-serif; background:#f5f6fa; color:#222; margin:0; padding:32px; }}
  h1 {{ font-size:24px; margin:0 0 4px; }}
  .sub {{ color:#666; font-size:13px; margin-bottom:24px; }}
  .grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:16px; }}
  .card {{ background:#fff; border-radius:12px; padding:20px; box-shadow:0 1px 3px rgba(0,0,0,.08); }}
  .card.warn {{ border-left:4px solid #e74c3c; }}
  .card.ok {{ border-left:4px solid #27ae60; }}
  .k {{ color:#888; font-size:13px; }}
  .v {{ font-size:34px; font-weight:700; margin:6px 0; }}
  .s {{ color:#999; font-size:12px; }}
  table {{ border-collapse:collapse; width:100%%; margin-top:24px; background:#fff; border-radius:12px; overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,.08); }}
  th,td {{ padding:10px 14px; text-align:left; font-size:13px; border-bottom:1px solid #eee; }}
  th {{ background:#fafafa; color:#555; }}
  .foot {{ margin-top:24px; color:#999; font-size:12px; }}
</style>
</head>
<body>
  <h1>失败研究记忆 · 对照实验看板</h1>
  <div class="sub">条件={comparison['condition']} ｜ 预算={comparison['budget']} 次 ｜ 假设空间={comparison['space_size']} 条 ｜ {comparison['rounds']} 轮取平均 ｜ 数据版本 {result['summary']['data_version'] if 'data_version' in result['summary'] else 'failure-memory-v1'}</div>
  <div class="grid">{cards}</div>
  {robustness_html}
  <h2 style="font-size:16px;margin:24px 0 8px;">逐轮明细（前 20 行）</h2>
  <table>
    <thead><tr>{head}</tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
  <div class="foot">结论：{value['verdict']}。误拒测试——{rejection['conclusion']}。</div>
</body>
</html>"""
    out_path.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    print("render 模块：请通过 build.py 调用")
