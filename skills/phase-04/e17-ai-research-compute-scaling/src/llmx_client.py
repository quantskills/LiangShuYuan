#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""llmx 真实调用网关（被测模型 DeepSeek-V4-Pro）。

职责：
1. 从环境变量 PANDA_LLM_KEY 读 key（不落盘、不打印）。
2. 对某任务全部题目做 R 轮串行迭代精修：
   轮1 直答；轮2..R 把上一轮完整答案回灌，要求逐题复核（含临界样本）。
   每轮输入含上一轮输出，串行依赖；temperature=0，非独立采样投票。
3. 逐轮记录真实 usage（prompt/completion/reasoning/total tokens）与墙钟耗时。
4. 把末轮输出按题号切分，逐题落 JSONL；成本按题目数均摊到每行
   （cost_of 求和后 = 该档整批累计 token）。

输出 JSONL 每行字段（兼容原 loader + 新增真实字段）：
  item_id, split, raw_output, call_count, compute_units, output_chars, wall_time_sec,
  token_mode, prompt_tokens, completion_tokens, reasoning_tokens, total_tokens

不依赖第三方包：纯 urllib + json。
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, load_json

CFG = load_json("config/study_config.json")
MODEL = CFG["frozen_model"]["model_id"]
ENDPOINT = CFG["frozen_model"]["endpoint"]
URL = ENDPOINT  # 已是完整 chat/completions 地址
BUDGETS = {b["id"]: b for b in CFG["budget_levels"]}
EVAL_FILES = {
    "T1": "data/evalset_t1.json",
    "T2": "data/evalset_t2.json",
    "T3": "data/evalset_t3.json",
}
ITEM_RE = re.compile(r"【\s*(T\d+[-_][A-Za-z0-9]+)\s*】")


def get_key() -> str:
    key = os.environ.get("PANDA_LLM_KEY", "").strip()
    if not key:
        raise RuntimeError("缺少环境变量 PANDA_LLM_KEY；key 只从环境变量读，禁止写入文件")
    return key


def _chat(messages: list, max_tokens: int, timeout: int = 420) -> dict:
    """单次 chat/completion，返回 {content, reasoning, usage, sec, raw_model}。"""
    key = get_key()
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": CFG["frozen_model"]["temperature"],
        "max_tokens": max_tokens,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        URL, data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    t0 = time.perf_counter()
    last_err = None
    for attempt in range(3):  # 瞬时错误重试，指数退避
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            d = json.loads(raw.decode("utf-8", "ignore"))
            break
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    else:
        raise RuntimeError(f"llmx 调用失败(重试3次): {type(last_err).__name__} {last_err}")
    sec = round(time.perf_counter() - t0, 3)
    if "error" in d:
        raise RuntimeError(f"llmx 返回错误: {str(d['error'])[:200]}")
    ch = d["choices"][0]["message"]
    u = d.get("usage", {})
    det = u.get("completion_tokens_details", {}) or {}
    return {
        "content": ch.get("content") or "",
        "reasoning": ch.get("reasoning_content") or "",
        "prompt_tokens": u.get("prompt_tokens", 0),
        "completion_tokens": u.get("completion_tokens", 0),
        "reasoning_tokens": det.get("reasoning_tokens", 0),
        "total_tokens": u.get("total_tokens", 0),
        "sec": sec,
        "raw_model": d.get("model", ""),
        "finish_reason": d["choices"][0].get("finish_reason"),
    }


def build_batch_prompt(task_id: str) -> tuple:
    """返回 (题目块文本, [item_id...], [item...])。"""
    items = load_json(EVAL_FILES[task_id])["items"]
    lines = []
    for it in items:
        lines.append(f"【{it['id']}】{it['prompt']}")
    qblock = "\n\n".join(lines)
    return qblock, [it["id"] for it in items], items


HEADER = (
    "你是量化研究判题助手。下面有若干道题，请逐题作答。\n"
    "输出格式：每题以 `【题号】` 开头，下一行给出该题要求格式的答案。\n"
    "只输出题号与答案，不要输出解释、序号列表或其他内容。\n\n"
)


def refine_prompt(round_idx: int, qblock: str, prev_content: str) -> str:
    """round_idx 从 1 开始。轮1直答；轮>=2 回灌上轮答案要求复核。"""
    if round_idx == 1:
        return HEADER + qblock
    instr = (
        f"【第{round_idx}轮复核】下面是你上一轮的作答。请逐题重新核对：重点检查处于判定阈值"
        "临界附近的样本，纠正任何误判；确认无误的题保持原答案。\n"
        "严格按 `【题号】` + 下一行答案的格式输出全部题目，只输出题号与答案。\n\n"
        "=== 上一轮你的作答 ===\n"
        f"{prev_content}\n"
        "=== 上一轮作答结束 ===\n\n"
        "=== 原始题目 ===\n"
        f"{qblock}\n"
    )
    return instr


def split_by_item(content: str, item_ids: list) -> dict:
    """把整批输出按【题号】切分 → {item_id: raw_output}。"""
    matches = list(ITEM_RE.finditer(content))
    out = {}
    if not matches:
        # 兜底：无法切分时，整段作为每题输出（判分会失败，但如实保留原始）
        for iid in item_ids:
            out[iid] = content.strip()
        return out, 0
    for i, m in enumerate(matches):
        iid = m.group(1)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        seg = content[start:end].strip()
        # 去掉可能的 markdown 代码围栏
        seg = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", seg).strip()
        out[iid] = seg
    return out, len(matches)


def run_budget(task_id: str, budget_id: str, out_dir: Path) -> dict:
    """跑一个 (任务, 档位) 的 R 轮串行精修，落盘一个 JSONL。"""
    b = BUDGETS[budget_id]
    R = b["refine_rounds"]
    qblock, item_ids, items = build_batch_prompt(task_id)
    max_tok = min(CFG["frozen_model"]["max_tokens_cap"], 4096)

    rounds = []
    prev = ""
    for r in range(1, R + 1):
        msg = refine_prompt(r, qblock, prev)
        resp = _chat([{"role": "user", "content": msg}], max_tokens=max_tok)
        rounds.append({"round": r, **resp})
        prev = resp["content"]

    # 累计真实 token（整批）
    tot_prompt = sum(x["prompt_tokens"] for x in rounds)
    tot_completion = sum(x["completion_tokens"] for x in rounds)
    tot_reasoning = sum(x["reasoning_tokens"] for x in rounds)
    tot_tokens = sum(x["total_tokens"] for x in rounds)
    tot_sec = round(sum(x["sec"] for x in rounds), 3)

    parsed, n_matched = split_by_item(prev, item_ids)
    n = len(item_ids)

    out_dir.mkdir(parents=True, exist_ok=True)
    jl = out_dir / f"{task_id}_{budget_id}.jsonl"
    with jl.open("w", encoding="utf-8") as f:
        for it in items:
            iid = it["id"]
            f.write(json.dumps({
                "item_id": iid,
                "split": it["split"],
                "raw_output": parsed.get(iid, ""),
                "call_count": R,
                # 成本按题数均摊：cost_of 求和 = 整档累计 token
                "compute_units": round(tot_tokens / n, 2),
                "output_chars": len(parsed.get(iid, "")),
                "wall_time_sec": round(tot_sec / n, 3),
                "token_mode": "real",
                "prompt_tokens": round(tot_prompt / n, 2),
                "completion_tokens": round(tot_completion / n, 2),
                "reasoning_tokens": round(tot_reasoning / n, 2),
                "total_tokens": round(tot_tokens / n, 2),
            }, ensure_ascii=False) + "\n")

    summary = {
        "task_id": task_id, "budget_id": budget_id, "rounds": R,
        "items": n, "matched_items": n_matched,
        "prompt_tokens": tot_prompt, "completion_tokens": tot_completion,
        "reasoning_tokens": tot_reasoning, "total_tokens": tot_tokens,
        "wall_time_sec": tot_sec,
        "per_round_total_tokens": [x["total_tokens"] for x in rounds],
        "model_returned": rounds[0]["raw_model"],
        "jsonl": str(jl.relative_to(ROOT)),
    }
    # 逐轮完整输入输出留痕（可核查）
    trace = out_dir / f"{task_id}_{budget_id}_trace.json"
    trace.write_text(json.dumps({
        "task_id": task_id, "budget_id": budget_id, "rounds": R,
        "final_output": prev,
        "rounds_detail": [
            {"round": x["round"], "prompt_chars": len(refine_prompt(x["round"], qblock, rounds[x["round"]-2]["content"] if x["round"] > 1 else "")),
             "output_content": x["content"], "reasoning_preview": x["reasoning"][:200],
             "total_tokens": x["total_tokens"], "reasoning_tokens": x["reasoning_tokens"],
             "sec": x["sec"], "finish_reason": x["finish_reason"]}
            for x in rounds
        ],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main():
    ap_args = sys.argv[1:]
    out_rel = ap_args[0] if ap_args else "runs/evo_real"
    only_task = ap_args[1] if len(ap_args) > 1 else None
    only_budget = ap_args[2] if len(ap_args) > 2 else None
    out_dir = ROOT / out_rel

    key = get_key()
    print(f"[LLMX] model={MODEL} key=***{key[-4:]} out={out_rel}")
    t0 = time.perf_counter()
    summaries = []
    for task in ("T1", "T2", "T3"):
        if only_task and task != only_task:
            continue
        for bid in ("B0", "B1", "B2", "B3", "B4"):
            if only_budget and bid != only_budget:
                continue
            s = run_budget(task, bid, out_dir)
            summaries.append(s)
            print(f"  {task}/{bid}: rounds={s['rounds']} tokens={s['total_tokens']} "
                  f"reasoning={s['reasoning_tokens']} matched={s['matched_items']}/{s['items']} "
                  f"sec={s['wall_time_sec']} per_round={s['per_round_total_tokens']}")
    wall = round(time.perf_counter() - t0, 2)
    manifest = {
        "model": MODEL, "returned_model_id": summaries[0]["model_returned"] if summaries else "",
        "temperature": CFG["frozen_model"]["temperature"],
        "source": "PandaAI llmx official gateway /v1/chat/completions (real calls)",
        "token_mode": "real",
        "key_fingerprint": "***" + key[-4:],
        "n_runs": len(summaries), "total_wall_sec": wall,
        "runs": summaries,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[LLMX DONE] {len(summaries)} runs in {wall}s -> {out_rel}/manifest.json")


if __name__ == "__main__":
    main()
