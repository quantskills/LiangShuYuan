#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""成本记录器。

v2.0 真实调用：网关 usage 返回精确 token，token_mode=real，
成本主口径 = 真实 total_tokens，辅以 reasoning_tokens / 墙钟耗时 / 调用轮数。
pilot 模式仍走 proxy 三件套（compute_units / 字符 / 耗时）并记录 token_mode=proxy。
金额网关未提供，绝不编造单价金额。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_json

CFG = load_json("config/study_config.json")
COST = CFG["cost_proxy"]


def cost_of(rows: list) -> dict:
    n = len(rows)
    cus = [r.get("compute_units") for r in rows]
    has_cu = any(c is not None for c in cus)
    cu_total = sum(c for c in cus if c is not None)
    chars = sum(r.get("output_chars", 0) for r in rows)
    calls = sum(r.get("call_count", 1) for r in rows)
    times = [r.get("wall_time_sec") for r in rows]
    has_t = any(t is not None for t in times)
    t_total = sum(t for t in times if t is not None)

    # v2.0 真实 token：优先用网关返回的精确 total_tokens / reasoning_tokens
    toks = [r.get("total_tokens") for r in rows]
    reals = [r.get("reasoning_tokens") for r in rows]
    has_real = COST["token_mode"] == "real" and any(t is not None for t in toks)
    tok_total = sum(t for t in toks if t is not None)
    real_reasoning = sum(t for t in reals if t is not None)

    if has_real:
        primary, primary_src = round(tok_total, 2), "total_tokens(网关usage真实值)"
    elif has_cu:
        primary, primary_src = round(cu_total, 3), "compute_units"
    else:
        primary, primary_src = round(chars / 4.0, 1), "output_chars_div4(代理，无平台算力数据时)"

    return {
        "token_mode": "real" if has_real else COST["token_mode"],
        "token_disclaimer": COST["token_note"],
        "call_count": calls,
        "compute_units": round(cu_total, 3) if has_cu else None,
        "total_tokens": round(tok_total, 2) if has_real else None,
        "reasoning_tokens": round(real_reasoning, 2) if has_real else None,
        "output_chars": chars,
        "token_proxy_chars_div4": round(chars / 4.0, 1),
        "wall_time_sec": round(t_total, 3) if has_t else None,
        "primary_cost": primary,
        "primary_cost_source": primary_src,
        "n_items": n,
    }


def cost_per_valid(cost: dict, valid_conclusions: int) -> dict:
    c = cost["primary_cost"]
    return {
        "primary_cost": c,
        "valid_conclusions": valid_conclusions,
        "cost_per_valid_conclusion": round(c / valid_conclusions, 3) if valid_conclusions else None,
        "note": "单位成本越低越好；分母为判分器认定的有效结论数(答对题数)。",
    }
