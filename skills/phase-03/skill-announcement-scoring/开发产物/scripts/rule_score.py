# -*- coding: utf-8 -*-
"""
公司公告利好利空打分 —— 规则引擎（纯函数，零第三方依赖，仅标准库）

与 LLM 版（公告LLM打分表_20260919.csv，DeepSeek-V4-pro 逐条读正文）互补：
  规则版 = 可复现、零成本、方向判定快（本文档）
  LLM 版 = 语义理解正文、强度更准

打分口径：score ∈ [-100, +100]，-100 强利空 ~ +100 强利好，0 中性。

用法：
  from rule_score import score_title, score_rows
  score, direction, reason = score_title("关于终止发行股份购买资产并募集配套资金的公告")

命令行：
  python scripts/rule_score.py --demo               # 内置样例
  python scripts/rule_score.py --csv ../公告LLM打分表_20260919.csv   # 全量打分并对比 LLM 版
"""
from __future__ import annotations
import csv
import io
import os
import sys


# 匹配顺序即优先级：先判"终止/风险/解禁"等利空，再判利好，最后中性兜底
def score_title(title: str):
    """对单条公告标题做规则打分，返回 (score:int, direction:str, reason:str)。"""
    t = title or ""

    # ---- 利空（最高优先级） ----
    if "终止" in t:
        return -60, "利空", "终止重组/收购/发行股份购买资产，预期崩塌"
    if "风险提示" in t or "异常波动" in t:
        return -40, "利空", "股票交易风险提示，监管关注/异常波动"
    if "限售股" in t and any(k in t for k in ["上市", "流通", "解禁"]):
        return -20, "利空", "限售股解禁上市，流通盘增加，抛压"

    # ---- 过程性文件（中性，先于利好判断，避免"收购XX的核查意见"误判成收购利好） ----
    _PROC = ["核查意见", "核查报告", "法律意见", "保荐书", "评估报告", "验资报告",
             "评级报告", "跟踪评级", "问询函", "鉴证报告", "审计报告", "独立财务顾问",
             "修订说明", "回复说明", "专项说明", "专项核查"]
    if any(k in t for k in _PROC):
        return 0, "中性", "过程性文件（核查/意见/保荐/评级/问询等），无新增实质信息"

    # ---- 利好 ----
    if ("发行股份" in t and "购买资产" in t) or "重大资产重组" in t or "吸收合并" in t:
        return +70, "利好", "发行股份购买资产/重大资产重组/吸收合并"
    if "筹划" in t and any(k in t for k in ["重组", "停牌", "购买", "发行"]):
        return +65, "利好", "筹划重组停牌，市场预期拉满"
    if "受理" in t:
        return +60, "利好", "重组/发行申请获交易所受理，过会概率上升"
    if any(k in t for k in ["收购", "购买资产", "股权转让"]):
        return +50, "利好", "现金收购/收购控制权/股权转让"
    if any(k in t for k in ["向特定对象发行", "非公开发行", "定增"]):
        return +30, "利好", "定增预案（看募投方向，科创>补流偿债）"
    if "回购" in t:
        return +30, "利好", "回购（注销 > 股权激励）"

    # ---- 中性 ----
    if any(k in t for k in ["可转债", "可转换", "金融债", "债券"]):
        return 0, "中性", "可转债/金融债等常规融资"
    if any(k in t for k in ["现金管理", "专户", "归还", "补流", "开立", "募集资金", "注销"]):
        return 0, "中性", "募集资金事务性噪音"

    return 0, "中性", "未命中规则，默认中性"


def score_rows(rows):
    """rows = [(date, code, name, title), ...] → list of dict。"""
    out = []
    for date, code, name, title in rows:
        s, d, r = score_title(title)
        out.append({
            "date": date, "code": code, "name": name, "title": title,
            "score": s, "direction": d, "reason": r,
        })
    return out


def _demo():
    samples = [
        ("20260919", "600825", "新华传媒", "关于筹划发行股份购买资产暨关联交易事项停牌的公告"),
        ("20260919", "301309", "万得凯", "关于终止发行股份及支付现金购买资产并募集配套资金事项的公告"),
        ("20260919", "603230", "内蒙新华", "内蒙古新华发行集团股份有限公司股票交易风险提示公告"),
        ("20260919", "603162", "海通发展", "关于首次公开发行部分限售股上市流通的公告"),
        ("20260919", "605198", "安德利", "关于收购宁波甬强科技有限公司控制权暨签署股权转让协议的公告"),
        ("20260919", "601825", "沪农商行", "关于2026年绿色金融债券(第一期)发行完毕的公告"),
        ("20260919", "688025", "杰普特", "关于向特定对象发行A股股票摊薄即期回报与填补措施的公告"),
    ]
    print("=" * 60)
    print("公告利好利空打分（规则引擎）—— 内置样例")
    print("=" * 60)
    for date, code, name, title in samples:
        s, d, r = score_title(title)
        print("%s %s %-6s | %+4d %s | %s" % (date, code, name, s, d, title[:32]))
    print("=" * 60)


def _run_csv(csv_path):
    if not os.path.exists(csv_path):
        print("CSV 不存在:", csv_path)
        return
    rows = list(csv.reader(io.open(csv_path, encoding="utf-8-sig")))
    data = rows[1:]
    # CSV 列: 代码,名称,公告标题,分数,方向,打分理由（LLM 版），无日期列 → 用空日期
    scored = score_rows([("", r[0], r[1], r[2]) for r in data])

    from collections import Counter
    rule_dir = Counter(x["direction"] for x in scored)
    llm_dir = Counter(r[4] for r in data)

    print("=" * 60)
    print("规则版 vs LLM 版 方向分布对照")
    print("=" * 60)
    print("方向     规则版   LLM版")
    for d in ["利好", "利空", "中性"]:
        print("%-6s  %5d   %5d" % (d, rule_dir.get(d, 0), llm_dir.get(d, 0)))

    # 方向一致性：规则版与 LLM 版方向一致的比例
    agree = sum(1 for x, r in zip(scored, data) if x["direction"] == r[4])
    print("方向一致率：%d/%d = %.1f%%" % (agree, len(data), agree / len(data) * 100))

    # 存规则版结果
    out_path = os.path.join(os.path.dirname(csv_path), "公告规则打分表_20260919.csv")
    with io.open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["代码", "名称", "公告标题", "分数", "方向", "打分理由"])
        for x in scored:
            w.writerow([x["code"], x["name"], x["title"], x["score"], x["direction"], x["reason"]])
    print("规则版结果已写入:", out_path)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--demo" in args or len(args) == 0:
        _demo()
    elif "--csv" in args:
        i = args.index("--csv")
        _run_csv(args[i + 1] if i + 1 < len(args) else "../公告LLM打分表_20260919.csv")
    else:
        _demo()
