#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则判分器：按任务类型客观判分，不依赖LLM裁判。

判分完全由 evalset 冻结的 answer/decision_rule 决定，消除裁判噪声，
确保边际收益曲线只反映"推理预算"这一个变量的影响。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_json

EVAL_FILES = {
    "T1": "data/evalset_t1.json",
    "T2": "data/evalset_t2.json",
    "T3": "data/evalset_t3.json",
}

# 三选一别名归一化
T1_ALIAS = {
    "effective_positive": "effective_positive", "positive": "effective_positive", "有效正向": "effective_positive",
    "effective_negative": "effective_negative", "negative": "effective_negative", "有效负向": "effective_negative",
    "ineffective": "ineffective", "无效": "ineffective", "不显著": "ineffective",
}


def _load_answers(task_id: str):
    data = load_json(EVAL_FILES[task_id])
    return {it["id"]: it for it in data["items"]}


def parse_model_output(task_id: str, raw: str):
    """从模型原始输出解析出规范化答案。"""
    raw = (raw or "").strip()
    if task_id == "T1":
        # 抓取第一个三选一关键词
        low = raw.lower()
        for key, norm in T1_ALIAS.items():
            if key.lower() in low:
                return norm
        # 退而求其次：找 effective_xxx
        m = re.search(r"effective[_-](positive|negative)", low)
        return f"effective_{m.group(1)}" if m else "__UNPARSED__"
    if task_id == "T2":
        low = raw.strip().lower()
        # 新版：true/false 论断判断（真实数据题）
        if low in ("true", "false", "正确", "错误"):
            return "true" if low in ("true", "正确") else "false"
        if low.startswith("true"):
            return "true"
        if low.startswith("false"):
            return "false"
        # 旧版：KP 要点列表
        kps = re.findall(r"KP\s*[1-9]\d*", raw.upper().replace("K P", "KP"))
        kps = [re.sub(r"\s+", "", k) for k in kps]
        return sorted(set(kps))
    if task_id == "T3":
        # 解析 key: value 形式；支持中文冒号
        result = {}
        for line in raw.splitlines():
            m = re.match(r"\s*[-*]?\s*([^:：]+)[:：]\s*([-+]?\d+(?:\.\d+)?)\s*%?\s*", line)
            if m:
                key = m.group(1).strip().lstrip("-* ").strip()
                result[key] = float(m.group(2))
        return result
    return None


def score_item(task_id: str, item_id: str, parsed) -> dict:
    """对单题判分，返回 {correct, partial, detail}。"""
    bank = _load_answers(task_id)
    item = bank[item_id]
    ans = item["answer"]

    if task_id == "T1":
        ok = parsed == ans
        return {"correct": 1 if ok else 0, "partial": 0.0,
                "detail": f"pred={parsed} truth={ans}", "answer": ans, "pred": parsed}

    if task_id == "T2":
        # 新版：true/false 直接判等
        if isinstance(ans, str) and ans.lower() in ("true", "false"):
            ok = 1 if str(parsed).lower() == ans.lower() else 0
            return {"correct": ok, "partial": float(ok),
                    "detail": f"pred={parsed} truth={ans}", "answer": ans, "pred": parsed}
        # 旧版：KP 要点集合判分
        pred = set(parsed or [])
        truth = set(ans)
        if not pred:
            return {"correct": 0, "partial": 0.0, "detail": "no KP parsed", "answer": ans, "pred": parsed}
        tp = len(pred & truth)
        precision = tp / len(pred)
        recall = tp / len(truth)
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        ok = 1 if pred == truth else 0
        return {"correct": ok, "partial": round(f1, 4),
                "detail": f"tp={tp} pred={sorted(pred)} truth={sorted(truth)} f1={f1:.3f}",
                "answer": ans, "pred": parsed}

    if task_id == "T3":
        pred = parsed or {}
        tol = item.get("tolerance_pct", 1.0)
        hits = 0
        detail_parts = []
        for k, v in ans.items():
            pv = pred.get(k)
            if pv is None:
                # 尝试模糊键匹配
                for pk, pvv in pred.items():
                    if k in pk or pk in k:
                        pv = pvv
                        break
            if pv is None:
                detail_parts.append(f"{k}:missing")
                continue
            if isinstance(v, (int, float)):
                okv = abs(pv - v) <= abs(v) * tol / 100.0 + 1e-9
            else:
                okv = str(pv).strip() == str(v).strip()
            hits += 1 if okv else 0
            detail_parts.append(f"{k}:{'ok' if okv else f'pred={pv}/truth={v}'}")
        n = len(ans)
        partial = hits / n
        return {"correct": 1 if hits == n else 0, "partial": round(partial, 4),
                "detail": "; ".join(detail_parts), "answer": ans, "pred": parsed}

    raise ValueError(f"unknown task {task_id}")


def score_run(task_id: str, outputs: dict) -> dict:
    """对一个任务某档位的全部输出判分。outputs: {item_id: raw_string}"""
    bank = _load_answers(task_id)
    results = []
    for iid, raw in outputs.items():
        parsed = parse_model_output(task_id, raw)
        r = score_item(task_id, iid, parsed)
        r["item_id"] = iid
        r["split"] = bank[iid]["split"]
        results.append(r)
    n = len(results)
    correct = sum(r["correct"] for r in results)
    partial = sum(r["partial"] for r in results) / n if n else 0.0
    return {
        "task_id": task_id,
        "n_items": n,
        "n_correct": correct,
        "accuracy": round(correct / n, 4) if n else 0.0,
        "partial_score": round(partial, 4),
        "valid_conclusions": correct,   # 有效结论数 = 正确判定的题数
        "errors": n - correct,
        "items": results,
    }


if __name__ == "__main__":
    # 冒烟：满分答案应判全对
    for tid, ef in EVAL_FILES.items():
        bank = _load_answers(tid)
        fake = {}
        for it in bank.values():
            ans = it["answer"]
            if tid == "T1":
                fake[it["id"]] = ans
            elif tid == "T2":
                # 兼容 true/false(新版) 与 KP列表(旧版)
                fake[it["id"]] = ans if isinstance(ans, str) else ", ".join(ans)
            else:
                fake[it["id"]] = "\n".join(f"{k}: {v}" for k, v in ans.items())
        r = score_run(tid, fake)
        print(f"[SMOKE] {tid} perfect answer -> accuracy={r['accuracy']} (expect 1.0)")
        assert r["accuracy"] == 1.0, f"{tid} scorer broken: {r}"
    print("[PASS] 判分器冒烟测试通过")
