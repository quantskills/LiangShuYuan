#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模型适配器。

两种模式：
- pilot  : 确定性模拟器，仅验证管线与边际收益/停止规则逻辑是否跑通。
           【警告】pilot 产出的数字不是研究结论，不得写入最终报告作为真实结果。
- evo    : 读取人工从 EVO 网页真实运行后录入的输出文件（JSONL）。
           真实结论只能用此模式产生。

任何模式都输出统一结构：{item_id, raw_output, call_count, compute_units, output_chars, wall_time_sec}
"""
import random
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_json

# 各档预算：模拟模型的"答对概率"随推理预算单调递增但边际递减（这是模拟器假设，非真实测量）
# v1.1 方法学修订：temperature=0 下输出确定，取消多次独立采样投票；
# 所有档位均为单次调用(calls=1)，算力成本随推理token预算(0/512/1024/1536/2048)递增。
BUDGET_PROFILE = {
    "B0": {"p_correct": 0.55, "calls": 1, "compute_units": 1.0, "reasoning_tokens": 0},
    "B1": {"p_correct": 0.66, "calls": 1, "compute_units": 2.0, "reasoning_tokens": 512},
    "B2": {"p_correct": 0.74, "calls": 1, "compute_units": 3.6, "reasoning_tokens": 1024},
    "B3": {"p_correct": 0.79, "calls": 1, "compute_units": 5.5, "reasoning_tokens": 1536},
    "B4": {"p_correct": 0.805, "calls": 1, "compute_units": 7.5, "reasoning_tokens": 2048},
}

EVAL_FILES = {
    "T1": "data/evalset_t1.json",
    "T2": "data/evalset_t2.json",
    "T3": "data/evalset_t3.json",
}


def _truth_string(task_id: str, item: dict) -> str:
    ans = item["answer"]
    if task_id == "T1":
        return ans
    if task_id == "T2":
        return ans if isinstance(ans, str) else ", ".join(ans)
    return "\n".join(f"{k}: {v}" for k, v in ans.items())


def _wrong_string(task_id: str, item: dict, rng: random.Random) -> str:
    """构造一个看似合理但错误的输出，用于模拟答错。"""
    if task_id == "T1":
        opts = ["effective_positive", "effective_negative", "ineffective"]
        wrong = [o for o in opts if o != item["answer"]]
        return rng.choice(wrong)
    if task_id == "T2":
        ans = item["answer"]
        # 新版：true/false 论断题，答错就取反
        if isinstance(ans, str) and ans.lower() in ("true", "false"):
            return "false" if ans.lower() == "true" else "true"
        # 旧版：KP 要点列表
        ansset = set(ans)
        extra = set(item.get("distractors", []))
        if ansset and rng.random() < 0.5:
            return ", ".join(sorted(ansset - {rng.choice(list(ansset))}))
        return ", ".join(sorted(ansset | {rng.choice(list(extra))})) if extra else ", ".join(sorted(ansset))
    ans = item["answer"]
    keys = list(ans.keys())
    k = rng.choice(keys)
    out = {kk: vv for kk, vv in ans.items()}
    out[k] = float(out[k]) * rng.uniform(0.5, 1.8)
    return "\n".join(f"{kk}: {round(vv,3)}" for kk, vv in out.items())


def run_pilot(task_id: str, budget_id: str, seed: int = 42) -> list:
    prof = BUDGET_PROFILE[budget_id]
    # 用确定性 crc32 而非内置 hash()：后者每进程随机化，导致同一 seed 结果不可复现
    task_salt = zlib.crc32(task_id.encode("utf-8")) & 0xFFFF
    budget_salt = zlib.crc32(budget_id.encode("utf-8")) & 0xFFFF
    rng = random.Random(seed ^ task_salt ^ budget_salt)
    bank = load_json(EVAL_FILES[task_id])["items"]
    rows = []
    for item in bank:
        correct = rng.random() < prof["p_correct"]
        raw = _truth_string(task_id, item) if correct else _wrong_string(task_id, item, rng)
        # 输出字符数随推理预算略增（模拟"想得更多写得更长"）
        base_chars = len(raw)
        chars = int(base_chars * (1 + 0.12 * BUDGET_PROFILE[budget_id]["calls"]))
        rows.append({
            "item_id": item["id"],
            "split": item["split"],
            "raw_output": raw,
            "call_count": prof["calls"],
            "compute_units": prof["compute_units"],
            "output_chars": chars,
            "wall_time_sec": round(0.3 * prof["calls"] + rng.uniform(0.05, 0.2), 4),
        })
    return rows


def load_evo_outputs(path: str) -> list:
    """读取 EVO 真实运行的输出 JSONL。
    每行格式：{"item_id","split","raw_output","call_count","compute_units","output_chars","wall_time_sec"}
    compute_units 缺失时留空，由 metrics 用 output_chars/4 代理并明确标注。
    """
    p = Path(path)
    rows = []
    for ln, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        row = __import__("json").loads(line)
        required = {"item_id", "raw_output"}
        if not required.issubset(row):
            raise ValueError(f"{p}:{ln} 缺少必需字段 {required - set(row)}")
        row.setdefault("split", "holdout")
        row.setdefault("call_count", 1)
        row.setdefault("compute_units", None)
        row.setdefault("output_chars", len(row["raw_output"]))
        row.setdefault("wall_time_sec", None)
        rows.append(row)
    return rows


if __name__ == "__main__":
    r = run_pilot("T1", "B0")
    print(f"[PILOT] sample rows={len(r)} first={r[0]['item_id']} chars={r[0]['output_chars']}")
    print("[NOTE] pilot 为确定性模拟器，数字仅供管线自检，不构成研究结论。")
