#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""费用折算：真实 token × 参考单价 → 人民币金额（明确标注非网关账单）。

单价口径对齐官方参考包 real_llm_scan.py：
  输入 ¥0.002/1k token，输出 ¥0.008/1k token（DeepSeek 档公开参考价）。
网关 usage 只给 token 不给金额，故金额为「参考单价折算」，不是网关账单，全程显式标注。

数据来自逐题 JSONL 的 prompt_tokens / completion_tokens 真实拆分（网关 usage）。
"""
from __future__ import annotations

import json
from pathlib import Path

PRICE_INPUT_PER_1K = 0.002
PRICE_OUTPUT_PER_1K = 0.008
PRICE_NOTE = ("输入 ¥0.002/1k、输出 ¥0.008/1k（DeepSeek 档公开参考价，"
              "非网关账单；网关仅返回 usage token，不返回金额）")

ORDER = ["B0", "B1", "B2", "B3", "B4"]


def fold_yuan(prompt_tokens: float, completion_tokens: float) -> float:
    """按输入/输出拆分精确折算费用（元）。"""
    return round(prompt_tokens / 1000 * PRICE_INPUT_PER_1K
                 + completion_tokens / 1000 * PRICE_OUTPUT_PER_1K, 6)


def aggregate_real_cost(runs_dir: Path) -> dict:
    """从逐题 JSONL 聚合每个预算档的真实 prompt/completion token 与折算费用。

    JSONL 每行是「一题在本档的最终输出」，其 prompt/completion 是该档累计调用之和
    （llmx_client 逐轮累加写入），故直接求和即为该档真实用量。
    """
    out = {}
    for b in ORDER:
        pt = ct = tt = 0.0
        n = 0
        for jf in sorted(runs_dir.glob(f"*_{b}.jsonl")):
            for line in jf.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                pt += r.get("prompt_tokens") or 0
                ct += r.get("completion_tokens") or 0
                tt += r.get("total_tokens") or 0
                n += 1
        out[b] = {
            "prompt_tokens": round(pt, 2),
            "completion_tokens": round(ct, 2),
            "total_tokens": round(tt, 2),
            "cost_yuan": fold_yuan(pt, ct),
            "n_items": n,
        }
    return out
