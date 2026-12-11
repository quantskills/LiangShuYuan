#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 EVO 网页手动跑所需的全部提示词卡 + 录入模板。

运行：python scripts/make_evo_kit.py
产物：
  evo_workspace/prompts/<TASK>_<BUDGET>.md   每档提示词（复制到EVO对话框）
  evo_workspace/INPUT_SOP.md                 完整操作步骤
  templates/input_index.csv                  输入索引模板
  templates/output_index.csv                 输出索引模板
  templates/call_log.csv                     调用日志模板（成本代理）
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from common import ROOT, load_json

CFG = load_json("config/study_config.json")
BUDGETS = CFG["budget_levels"]
TASKS = CFG["tasks"]
EVAL_FILES = {"T1": "data/evalset_t1.json", "T2": "data/evalset_t2.json", "T3": "data/evalset_t3.json"}


def budget_instruction(b: dict) -> str:
    """按冻结配置生成预算档指令（v2.0：串行迭代精修轮数）。

    被测模型 temperature=0，独立采样投票会退化为同一结果，故预算档定义为
    “串行迭代精修轮数”：轮1直答，轮2..5把上轮完整答案回灌要求逐题复核。
    每轮输入含上轮输出，串行依赖；累计真实token严格单调递增，属调用预算。
    主路径已由 llmx 网关自动执行（src/llmx_client.py），本卡为网页手跑备用路径。
    """
    bid = b["id"]
    R = b["refine_rounds"]
    if bid == "B0":
        return "【预算档B0｜1轮】直接给出全部题目最终答案，不要复核。严格按题目输出格式。"
    if bid == "B1":
        return "【预算档B1｜2轮】第1轮直答；第2轮回灌你的答案逐题复核1次（重点查临界样本），给最终答案。严格按题目输出格式。"
    if bid == "B2":
        return "【预算档B2｜3轮】直答后连续复核2次，每次回灌上一轮答案逐题检查，给最终答案。严格按题目输出格式。"
    if bid == "B3":
        return "【预算档B3｜4轮】直答后连续复核3次，含临界样本重点检查，给最终答案。严格按题目输出格式。"
    if bid == "B4":
        return "【预算档B4｜5轮】直答后连续复核4次，末轮对全部题统一自检，给最终答案。严格按题目输出格式。"


def make_prompts():
    pdir = ROOT / "evo_workspace" / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for t in TASKS:
        tid = t["id"]
        bank = load_json(EVAL_FILES[tid])["items"]
        for b in BUDGETS:
            bid = b["id"]
            lines = [
                f"# EVO 提示词卡：{tid} {t['name']} / {bid} {b['label']}",
                "",
                f"> 被测模型：{CFG['frozen_model']['model_id']}（冻结；temperature={CFG['frozen_model']['temperature']}）",
                f"> 预算参数：refine_rounds={b['refine_rounds']}, max_calls={b['max_calls']}（串行精修轮数=调用次数）",
                f"> {b['description']}",
                "",
                "## 指令（整块复制到EVO对话框）",
                "",
                "```",
                budget_instruction(b),
                "",
                "你是量化研究判题助手。下面是若干题目，逐题作答。",
                "输出格式：每题以 `【题号】` 开头，下一行给出该档要求格式的答案。",
                "不要输出题号与答案以外的内容。",
                "",
            ]
            for it in bank:
                lines.append(f"【{it['id']}】{it['prompt']}")
                lines.append("")
            lines.append("```")
            fp = pdir / f"{tid}_{bid}.md"
            fp.write_text("\n".join(lines), encoding="utf-8")
            manifest.append({"task": tid, "budget": bid, "file": str(fp.relative_to(ROOT)), "n_items": len(bank)})
    (pdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def make_templates():
    # 输入索引
    with open(ROOT / "templates" / "input_index.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["run_id", "task_id", "budget", "item_id", "prompt_sha256", "prompt_text", "frozen_model", "timestamp"])
    # 输出索引
    with open(ROOT / "templates" / "output_index.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["run_id", "task_id", "budget", "item_id", "raw_output", "parsed_answer", "correct", "timestamp"])
    # 调用日志（成本代理）
    with open(ROOT / "templates" / "call_log.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["run_id", "task_id", "budget", "item_id", "call_index", "compute_units",
                    "output_chars", "wall_time_sec", "token_mode"])


def make_sop():
    sop = """# EVO 网页手动跑 SOP（真实数据来源）

## 目的
用冻结模型 DeepSeek-V4-Pro 跑出 B0–B4 五档真实输出，作为本研究结论的唯一数据来源。
pilot 目录的数字只是管线自检，禁止写入最终报告。

## 主路径（推荐）：llmx 网关程序化真实调用
被测模型经 PandaAI 官方 llmx 网关调用（/v1/chat/completions），key 从环境变量读、不落盘：
```bash
export PANDA_LLM_KEY='<你的网关key>'
python src/llmx_client.py runs/evo_real          # 全跑 3任务×5档
# 或单组：python src/llmx_client.py runs/evo_real T1 B2
```
- 每档 R 轮串行精修（R=1..5）：轮1直答，轮2..R 回灌上轮答案逐题复核；每轮真实记录 usage。
- 产物：`runs/evo_real/manifest.json`（真实清册）+ `<TASK>_<BUDGET>.jsonl`（逐题真实token）+ `_trace.json`（逐轮留痕）。
- 预算档 = 调用轮数，累计真实 token 实测严格单调；temperature=0，非独立采样投票。

## 备用路径：EVO 网页手动跑（网关不可用时）
1. 打开 `evo_workspace/prompts/<TASK>_<BUDGET>.md`，复制「指令」代码块（已改为多轮回灌口径）。
2. 粘贴进 EVO 对话框；B1–B4 需把上一轮答案回灌再发，重复到该档轮数。
3. 按 `【题号】` 切分，逐题录入 `evo_workspace/runs/<run_id>/<TASK>_<BUDGET>.jsonl`，
   每行：{"item_id":"T1-D01","split":"dev","raw_output":"...",
   "call_count":轮数,"compute_units":真实token或null,"output_chars":n,"wall_time_sec":s}。

## 收尾（分析）
```bash
python src/pipeline_v2.py --mode evo --evo-dir runs/evo_real --out runs/evo_real_v2
python src/report.py --result runs/evo_real_v2/result.json --out reports/report_real.md
python scripts/review_pack.py --result runs/evo_real_v2/result.json
```
生成真实边际收益曲线、停止判定、dev定档holdout验证、V 建议与正式报告。

## 诚信红线
- 不得用 pilot 数字冒充真实结果。
- token 为网关 usage 真实值；金额网关未提供，不得编造单价金额。
- 停止阈值 theta 已冻结，不得看完结果后回头改。
"""
    (ROOT / "evo_workspace" / "INPUT_SOP.md").write_text(sop, encoding="utf-8")


def main():
    m = make_prompts()
    make_templates()
    make_sop()
    print(f"[EVO KIT] 生成提示词卡 {len(m)} 张:")
    for x in m:
        print(f"  {x['task']:<3} {x['budget']:<3} -> {x['file']} ({x['n_items']}题)")
    print("[EVO KIT] 模板与SOP已生成")


if __name__ == "__main__":
    main()
