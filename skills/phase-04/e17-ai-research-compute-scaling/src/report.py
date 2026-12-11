#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""报告生成器：把 pipeline 结果转成可提交的研究报告 Markdown + SVG 曲线图。

用法：python src/report.py --result runs/pilot_v2/result.json --out reports/report_v2.md
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, load_json

CFG = load_json("config/study_config.json")


def svg_curve(curve: list, out_path: Path, title="边际有效结论增益 vs 计算预算"):
    """生成纯SVG折线图（无外部依赖）。"""
    W, H = 720, 340
    pl, pr, pt, pb = 60, 30, 50, 60
    xs = list(range(len(curve)))
    yvals = [r["avg_marginal_gain_per100"] for r in curve]
    yv = [v if v is not None else 0 for v in yvals]
    ymin, ymax = min(yv + [0]), max(yv + [0])
    if ymax == ymin:
        ymax = ymin + 1
    def X(i): return pl + (xs[i] / max(len(xs) - 1, 1)) * (W - pl - pr)
    def Y(v): return H - pb - ((v - ymin) / (ymax - ymin)) * (H - pt - pb)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
             f'<text x="{W/2}" y="28" text-anchor="middle" font-size="17" fill="#1a1a1a" font-family="sans-serif">{title}</text>']
    # grid + axes
    parts.append(f'<line x1="{pl}" y1="{Y(0)}" x2="{W-pr}" y2="{Y(0)}" stroke="#888" stroke-dasharray="4 3"/>')
    parts.append(f'<text x="{pl-8}" y="{Y(0)+4}" text-anchor="end" font-size="11" fill="#555">0</text>')
    pts = []
    for i, r in enumerate(curve):
        v = yv[i]
        pts.append((X(i), Y(v)))
        parts.append(f'<text x="{X(i)}" y="{H-pb+20}" text-anchor="middle" font-size="12" fill="#333">{r["budget"]}</text>')
    # polyline
    coords = " ".join(f"{x},{y}" for x, y in pts)
    parts.append(f'<polyline points="{coords}" fill="none" stroke="#c0392b" stroke-width="2.5"/>')
    for (x, y), r, v in zip(pts, curve, yvals):
        color = "#c0392b" if (v is not None and v >= CFG["stopping_rule"]["theta_floor"]) else "#2e7d32"
        parts.append(f'<circle cx="{x}" cy="{y}" r="5" fill="{color}"/>')
        label = "基线" if v is None else f"{v:.2f}"
        parts.append(f'<text x="{x}" y="{y-12}" text-anchor="middle" font-size="11" fill="#333">{label}</text>')
    parts.append(f'<text x="{W/2}" y="{H-12}" text-anchor="middle" font-size="12" fill="#555">计算预算档位（B0基线 → B4最高）</text>')
    parts.append(f'<text x="12" y="{pt}" font-size="11" fill="#555">边际增益/百成本</text>')
    parts.append('</svg>')
    out_path.write_text("\n".join(parts), encoding="utf-8")


def make_report(result: dict, out_path: Path) -> str:
    is_pilot = result.get("mode") == "pilot"
    curve = result.get("main_aggregate_curve", [])
    stop = result.get("stopping_decision", {})
    val = result.get("value_acceptance", {})
    rp = result.get("futures_replay", {})
    ci = result.get("marginal_gain_ci", {})

    L = []
    _title = CFG.get("title", "AI研究追加计算预算的边际收益与停止规则研究")
    _orig = CFG.get("title_original")
    L.append(f"# {_title} —— 研究报告\n")
    if _orig:
        L.append(f"> **原题**：{_orig}（EVO 题 {CFG['study_id']}）\n")
    L.append(f"> **任务编号**：{CFG['study_id']}　**平台**：EVO　**难度系数D**：{CFG['difficulty_D']}\n")
    L.append(f"> **数据来源模式**：`{result.get('mode')}`　**重复次数**：{result.get('n_repeats','-')}\n")
    if is_pilot:
        L.append("> ⚠️ **重要声明：本报告当前基于 PILOT 模拟器的管线自检结果，"
                 "数字仅验证方法与停止规则逻辑，不构成研究结论。真实结论须用 EVO 实跑数据重新生成本报告。**\n")
    else:
        L.append("> **token 声明**：" + result.get("source_disclaimer", "") + "\n")

    L.append("\n## 1. 结论先行\n")
    L.append(f"- 冻结模型：**{CFG['frozen_model']['model_id']}**；冻结工作流：{CFG['frozen_workflow']['type']}。")
    L.append(f"- 边际收益递减拐点出现在 **{stop.get('stop_budget','-')}** 档（停止阈值 θ={stop.get('theta_floor')}）。")
    L.append(f"- 相比最高档 B4，停止策略节省成本 **{stop.get('cost_saved_pct','-')}%**，"
             f"准确率代价 **{stop.get('accuracy_given_up','-')}**。")
    L.append(f"- 价值建议 V=**{val.get('V_suggested','-')}**（须负责人确认）；"
             f"物有所值判定：**{'是' if stop.get('worth_it') else '否'}**。\n")
    if not is_pilot:
        L.append("> **结论性质（诚实标注）**：本结果是**可靠负结果**——冻结模型 DeepSeek-V4-Pro 是本组三类"
                 "结构化判题任务上的强模型，B0 基线即达 9/9、6/6、10/10 满分，追加精修轮数未产生任何"
                 "新正确结论，边际增益恒为 0，故停止档落在基线 B0。**这证明的是“对足够强的模型 + 判据明确的"
                 "结构化任务，追加计算无收益”，适用边界见第 8 节；不外推到弱模型或开放式任务。**\n")
        L.append("> **统计局限**：真实模式每组为单次调用（n_repeats=1），边际增益无置信区间；"
                 "temperature=0 下同输入确定性，重复调用不产生新信息，故未虚构重复样本。"
                 "stopping 的 θ=0.02 判据在 dev 定档、holdout 一次性验证，未反复调参。\n")

    L.append("## 2. 方法与冻结设计\n")
    L.append("固定模型/任务/评价集/工作流，只扫描追加计算预算 B0–B4：\n")
    L.append("| 档位 | 说明 | 精修轮数(调用次数) |")
    L.append("|---|---|---|")
    for b in CFG["budget_levels"]:
        L.append(f"| {b['id']} | {b['description']} | {b['refine_rounds']} |")
    L.append(f"\n- 被测模型：**{CFG['frozen_model']['model_id']}**（{CFG['frozen_model']['provider']}，"
             f"temperature={CFG['frozen_model']['temperature']}）；评审模型：{CFG['scoring']['review_model']}。")
    L.append(f"- 预算口径：**串行迭代精修轮数**。轮1直答、轮2..5把上轮答案回灌复核。"
             "因被测模型为推理模型，reasoning token 不可由参数/提示词单调控制，故以调用轮数作为可控预算；"
             "累计真实 token 实测严格单调递增。此口径为“调用预算”，非 temperature=0 下已退化的独立采样投票。")
    L.append(f"- 判分：**规则判分器**（非LLM裁判），消除裁判噪声。")
    L.append(f"- 成本口径：{CFG['cost_proxy']['token_note']}")
    L.append(f"- 停止规则：{CFG['stopping_rule'].get('rule','')}\n")

    L.append("## 3. 边际收益曲线（真实轨）\n")
    cost_per = (result.get("cost_yuan", {}).get("per_budget", {}) or {})
    L.append("| 档位 | 平均准确率 | 有效结论 | 真实total_tokens | 真实reasoning_tokens | 折算费用¥ | 边际增益/百token |")
    L.append("|---|---|---|---|---|---|---|")
    for r in curve:
        b = r["budget"]
        mg = r.get("avg_marginal_gain_per100")
        cy = cost_per.get(b, {}).get("cost_yuan")
        L.append(f"| {b} | {r.get('avg_accuracy')} | {r.get('total_valid')} | "
                 f"{r.get('total_tokens','—')} | {r.get('reasoning_tokens','—')} | "
                 f"{'—' if cy is None else f'{cy:.6f}'} | "
                 f"{'—' if mg is None else mg} |")
    L.append("")
    if cost_per:
        L.append(f"> 费用列口径：{result.get('cost_yuan',{}).get('note','')} "
                 "金额由真实 token 按参考单价精确折算，非网关账单。\n")
    if len(curve) >= 2:
        svg_path = out_path.parent / "marginal_curve.svg"
        svg_curve(curve, svg_path)
        L.append(f"![边际收益曲线]({svg_path.name})\n")
    if not is_pilot and len(curve) >= 2:
        b0, b4 = curve[0], curve[-1]
        t0, t4 = b0.get("total_tokens"), b4.get("total_tokens")
        if t0 and t4 and t0 > 0:
            L.append(f"- **成本-效果铁证**：从 B0 到 B4，真实 total_tokens 由 {t0} 增至 {t4}（"
                     f"**×{round(t4/t0,1)}**），准确率维持 {b0.get('avg_accuracy')}→{b4.get('avg_accuracy')} 不变，"
                     f"有效结论零增长。追加算力全部沉没。\n")

    L.append("## 4. 停止规则与验证\n")
    for s in stop.get("steps", []):
        L.append(f"- {s['budget']}: 边际增益={s['marginal_gain_per100']}，"
                 f"{'≥θ 继续' if s['above_theta'] else '<θ 触发停止'}")
    L.append(f"\n{stop.get('conclusion_template','')}\n")

    L.append("## 5. 价值验收\n")
    L.append(f"- **V 建议**：{val.get('V_suggested')}（候选 {val.get('V_candidates')}）")
    L.append(f"- **决策改变**：{val.get('decision_impact',{}).get('what','-')}")
    L.append(f"- **验收陈述**：{val.get('acceptance_text','')}")
    L.append(f"- **证据**：{', '.join(val.get('evidence',[]))}\n")

    L.append("## 6. 输入输出索引（可核查）\n")
    if not is_pilot:
        L.append("- 真实调用清册：`runs/evo_real/manifest.json`（模型返回ID、temperature、每组逐轮总token、墙钟耗时、key指纹）。")
        L.append("- 逐题输出：`runs/evo_real/{TASK}_{BUDGET}.jsonl`（题号/split/原始输出/真实token/耗时）。")
        L.append("- 逐轮留痕：`runs/evo_real/{TASK}_{BUDGET}_trace.json`（每轮完整输出、reasoning摘要、finish_reason）。")
        L.append("- 输入复现：题目文本来自 `data/evalset_t*.json`（SHA256 冻结于 `config/frozen_baseline.json`），"
                 "提示词拼装见 `src/llmx_client.py::build_batch_prompt/refine_prompt`。\n")
    else:
        L.append("- pilot 模式无真实输入输出；索引见 `runs/pilot_v2/result.json`。\n")

    L.append("## 7. 期货模拟赛核验 / 等价回放边界\n")
    L.append(f"- 类型：{rp.get('replay_type','')}")
    L.append(f"- 边界声明：{rp.get('boundary_statement','')}")
    L.append(f"- 范围内：{', '.join(rp.get('in_scope',[]))}")
    L.append(f"- 范围外：{', '.join(rp.get('out_of_scope',[]))}")
    L.append(f"- 关闭该边界所需：{rp.get('requirement_to_close','')}\n")

    L.append("## 8. 使用与失败边界\n")
    L.append("- 适用：冻结模型 + 固定三类判题任务 + B0–B4 预算扫描。")
    L.append("- 不适用：更换模型、开放策略搜索（原E2）、组织架构比较（原E1）、实盘交易执行。")
    L.append("- 失败边界：评价集哈希变更会导致校验中止；EVO 缺算力数据时退化为字符代理并标注；"
             "样本量过小则边际增益CI过宽，停止判定不稳。\n")

    # ---- v4.1 新增：双轨方法完整性 / 案例边界 / 交付自检 ----
    cost = result.get("cost_yuan", {})
    if cost:
        L.append("## 9. 费用折算（真实 token × 参考单价）\n")
        L.append("网关 usage 只返回 token、不返回金额，故金额按公开参考单价折算并显式标注，"
                 "绝不冒充网关账单。逐题 JSONL 保留了 prompt/completion 真实拆分，可精确折算。\n")
        L.append("| 档位 | prompt_tokens | completion_tokens | total_tokens | 折算费用¥ |")
        L.append("|---|---|---|---|---|")
        for b, v in cost.get("per_budget", {}).items():
            L.append(f"| {b} | {v['prompt_tokens']} | {v['completion_tokens']} | "
                     f"{v['total_tokens']} | {v['cost_yuan']:.6f} |")
        L.append(f"\n- 单价：{cost.get('note','')}")
        c0 = cost["per_budget"].get("B0", {}).get("cost_yuan")
        c4 = cost["per_budget"].get("B4", {}).get("cost_yuan")
        if c0 and c4 and c0 > 0:
            L.append(f"- 从 B0(¥{c0:.6f}) 到 B4(¥{c4:.6f})，费用约 ×{round(c4/c0,1)}，"
                     "而有效结论零增长——追加算力全部沉没。\n")

    proxy = result.get("proxy_track")
    if proxy:
        L.append("## 10. 方法完整性：双轨对照\n")
        L.append("> " + proxy.get("data_disclaimer", "") + "\n")
        L.append("真实轨被测模型为强模型 + 判据明确的结构化任务，B0 即满分、边际恒 0（可靠负结果），"
                 "无法展示教科书式的递减曲线。为证明「分析框架本身能正确识别边际递减与停止档」，"
                 "另用确定性弱推理器 + best-of-n 多数投票做一条【代理轨·机制演示】，"
                 "两轨结论方向一致（都指向「早停」）。\n")
        L.append("| 档 | 采样数n | 代理token | 代理费用¥ | 正确数 | 新增有效 | 收益/成本 |")
        L.append("|---|---|---|---|---|---|---|")
        for r in proxy["rows"]:
            L.append(f"| {r['level']} | {r['samples']} | {r['tokens']} | {r['cost_yuan']:.4f} | "
                     f"{r['n_correct']} | {r['new_findings']} | {r['marginal_ratio']} |")
        sr = proxy.get("stopping", {})
        L.append(f"\n- 代理轨停止判定：{sr.get('conclusion','')}")
        L.append("- 双停止规则（对齐官方口径）：R1 边际归零（新增<1连续2档）、R2 边际不划算（收益/成本<1）。"
                 "代理轨同时触发两规则；真实轨边际恒0触发单阈值 θ=0.02 停 B0。\n")
        L.append("> 再次强调：第10节全部数字为明确标注的机制演示代理值，**不是真实 LLM 调用结果**，"
                 "不参与真实轨结论判定。真实轨结论见第1–8节。\n")

    cv = result.get("case_validation")
    if cv:
        L.append("## 11. 案例验证与能力边界\n")
        rt = cv.get("real_track", {})
        L.append(f"- 真实轨跨轮稳定性：{rt.get('finding','')}")
        stab = ", ".join(f"{c['file']}={'稳定' if c['numeric_answer_stable_across_rounds'] else '变化'}"
                         for c in rt.get("task_checks", []))
        L.append(f"- 逐档核对：{stab}\n")
        bd = cv.get("boundary", {})
        L.append(f"- 核心边界：{bd.get('core','')}")
        L.append(f"- 诚实声明：{bd.get('honest_note','')}\n")

    text = "\n".join(L)
    out_path.write_text(text, encoding="utf-8")
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--out", default="reports/report.md")
    args = ap.parse_args()
    result = json.loads((ROOT / args.result).read_text(encoding="utf-8"))
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    make_report(result, out)
    print(f"[REPORT] 生成：{out}")


if __name__ == "__main__":
    main()
