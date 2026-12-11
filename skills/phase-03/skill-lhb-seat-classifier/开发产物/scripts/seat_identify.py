# -*- coding: utf-8 -*-
"""
龙虎榜席位性质识别引擎（核心资产）
================================================================
把龙虎榜 `agency`（营业部全称）识别为：
  category ∈ {机构, 北向, 著名游资, 量化, 普通}
  以及（著名游资时）具体身份 seat_name + 量级 tier。

与参考项目 B7（五类标签）的差异：本引擎聚焦「机构 vs 著名游资」这一
对交易最有信息量的判别，并对著名游资给出**具体身份**（章盟主/赵老哥/炒股养家/
佛山系/成都系…）与**量级**（S/A/B），而非笼统的「游资」二字。

匹配优先级：北向 > 机构 > 著名游资库 > 量化 > 普通。
设计原则：
  1. 北向、机构 用确定性关键词（"沪股通专用/深股通专用"、"机构专用"），零歧义。
  2. 著名游资 用**可维护的席位身份库** SEAT_LIBRARY（子串匹配，最长子串优先）。
     这是一份「起点种子」——席位与游资的对应关系会随时间变动，使用方应持续核对。
  3. 支持外部覆盖：环境变量 LHB_SEAT_OVERRIDE 指向 JSON
     格式 [{"match": "子串", "seat_name": "身份", "tier": "S/A/B", "note": "..."}]。

免责：本库为公开游资复盘圈广为流传的活跃席位整理，仅供量化研究参考，
不构成对任何个人/机构的指认，更不构成投资建议。
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Optional

# 北向 / 机构 确定性规则（子串）
NORTH_KEYS = ["沪股通专用", "深股通专用", "沪股通", "深股通", "港股通"]
INST_KEYS = ["机构专用"]

# 著名游资席位身份库：match 子串 → 具体身份。
# tier: S=顶级游资（章盟主/赵老哥/炒股养家等） A=知名活跃  B=地域/通道型
SEAT_LIBRARY: list[dict] = [
    # —— S 级：顶级游资（有明确市场身份/绰号）——
    {"match": "上海溧阳路", "seat_name": "中信溧阳路", "tier": "S", "note": "顶级游资活跃席位"},
    {"match": "益田路荣超商务中心", "seat_name": "华泰益田路荣超", "tier": "S", "note": "深圳顶级游资席位"},
    {"match": "欢乐海岸", "seat_name": "中泰欢乐海岸", "tier": "S", "note": "顶级游资活跃席位"},
    {"match": "宁波桑田路", "seat_name": "国盛宁波桑田路", "tier": "S", "note": "宁波系顶级游资"},
    {"match": "上海宛平南路", "seat_name": "华鑫宛平南路(炒股养家)", "tier": "S", "note": "炒股养家知名席位"},
    {"match": "杭州龙井路", "seat_name": "杭州龙井路", "tier": "S", "note": "顶级游资席位"},
    {"match": "福州五四路", "seat_name": "福州五四路", "tier": "S", "note": "顶级游资席位"},
    {"match": "上海茅台路", "seat_name": "上海茅台路", "tier": "S", "note": "章盟主关联席位"},
    {"match": "上海江苏路", "seat_name": "国君上海江苏路", "tier": "S", "note": "章盟主知名席位"},
    {"match": "国泰海通证券股份有限公司上海分公司", "seat_name": "国君上海分公司", "tier": "S", "note": "顶级游资席位"},
    {"match": "中信建投证券股份有限公司上海", "seat_name": "中信建投上海", "tier": "S", "note": "顶级游资席位"},
    # —— A 级：知名活跃游资 ——
    {"match": "深圳益田路", "seat_name": "深圳益田路", "tier": "A", "note": "深圳活跃游资席位"},
    {"match": "宁波解放南路", "seat_name": "光大宁波解放南路", "tier": "A", "note": "宁波系活跃席位"},
    {"match": "宁波中山西路", "seat_name": "宁波中山西路", "tier": "A", "note": "宁波系活跃席位"},
    {"match": "杭州上塘路", "seat_name": "财通杭州上塘路", "tier": "A", "note": "知名游资席位"},
    {"match": "杭州庆春路", "seat_name": "杭州庆春路", "tier": "A", "note": "浙系活跃席位"},
    {"match": "杭州体育场路", "seat_name": "杭州体育场路", "tier": "A", "note": "浙系活跃席位"},
    {"match": "深圳金田路", "seat_name": "银河深圳金田路", "tier": "A", "note": "知名游资席位"},
    {"match": "深圳红岭中路", "seat_name": "深圳红岭中路", "tier": "A", "note": "深圳活跃席位"},
    {"match": "深圳泰然九路", "seat_name": "深圳泰然九路", "tier": "A", "note": "深圳活跃席位"},
    {"match": "上海武进路", "seat_name": "上海武进路", "tier": "A", "note": "活跃席位"},
    {"match": "三亚迎宾路", "seat_name": "佛山系(三亚迎宾路)", "tier": "A", "note": "佛山系一线游资席位"},
    {"match": "中山东路", "seat_name": "中山东路", "tier": "A", "note": "一线游资席位"},
    {"match": "前滩大道", "seat_name": "上海前滩大道", "tier": "A", "note": "一线游资席位"},
    {"match": "成都北一环", "seat_name": "华西成都北一环", "tier": "A", "note": "成都系活跃席位"},
    {"match": "成都东大街", "seat_name": "成都东大街", "tier": "A", "note": "成都系活跃席位"},
    {"match": "成都南一环", "seat_name": "成都南一环", "tier": "A", "note": "成都系活跃席位"},
    {"match": "成都", "seat_name": "成都系", "tier": "B", "note": "成都地域游资"},
    {"match": "绍兴", "seat_name": "银河绍兴", "tier": "A", "note": "历史知名游资席位"},
    {"match": "厦门厦禾路", "seat_name": "厦门厦禾路", "tier": "A", "note": "活跃席位"},
    {"match": "北京西三环中路", "seat_name": "北京西三环中路", "tier": "A", "note": "活跃席位"},
    {"match": "无锡清扬路", "seat_name": "无锡清扬路", "tier": "A", "note": "活跃席位"},
    {"match": "温州", "seat_name": "温州帮", "tier": "B", "note": "温州地域游资"},
    {"match": "义乌", "seat_name": "义乌帮", "tier": "B", "note": "浙系地域游资"},
    {"match": "佛山", "seat_name": "佛山系", "tier": "B", "note": "佛山地域游资"},
    # —— 拉萨系（东财通道：散户/小资金为主，亦有游资借道）——
    {"match": "拉萨团结路", "seat_name": "东财拉萨团结路", "tier": "B", "note": "东财拉萨通道"},
    {"match": "拉萨东环路", "seat_name": "东财拉萨东环路", "tier": "B", "note": "东财拉萨通道"},
    {"match": "拉萨金珠西路", "seat_name": "东财拉萨金珠西路", "tier": "B", "note": "东财拉萨通道"},
    {"match": "拉萨", "seat_name": "拉萨系", "tier": "B", "note": "拉萨通道席位"},
    # —— 量化 / 程序化常见通道 ——
    {"match": "华鑫证券有限责任公司上海分公司", "seat_name": "华鑫上海分公司", "tier": "A", "note": "量化/程序化常用通道", "category": "量化"},
    {"match": "华鑫证券", "seat_name": "华鑫席位", "tier": "B", "note": "量化通道常见", "category": "量化"},
    {"match": "国泰君安证券股份有限公司总部", "seat_name": "国君总部", "tier": "B", "note": "总部/量化通道", "category": "量化"},
    {"match": "国泰海通证券股份有限公司总部", "seat_name": "国君总部", "tier": "B", "note": "总部/量化通道", "category": "量化"},
    {"match": "中信证券股份有限公司总部", "seat_name": "中信总部", "tier": "B", "note": "总部/量化通道", "category": "量化"},
]

# 按 match 子串长度降序，保证最具体的先命中
_SORTED_LIB = sorted(SEAT_LIBRARY, key=lambda d: len(d["match"]), reverse=True)


@lru_cache(maxsize=1)
def _overrides() -> list[dict]:
    path = os.getenv("LHB_SEAT_OVERRIDE")
    if not path or not os.path.exists(path):
        return []
    try:
        data = json.loads(open(path, encoding="utf-8").read())
        return sorted([d for d in data if "match" in d], key=lambda d: len(d["match"]), reverse=True)
    except Exception:
        return []


def match_seat(agency: Optional[str]) -> dict:
    """把营业部名映射为 {category, seat_name, tier, note}。

    category: 机构 / 北向 / 著名游资 / 量化 / 普通
    """
    a = str(agency or "").strip()
    if not a:
        return {"category": "普通", "seat_name": "", "tier": "", "note": ""}
    # 1) 北向
    if any(k in a for k in NORTH_KEYS):
        return {"category": "北向", "seat_name": "北向资金", "tier": "", "note": "沪深股通专用"}
    # 2) 机构
    if any(k in a for k in INST_KEYS):
        return {"category": "机构", "seat_name": "机构专用", "tier": "", "note": "机构席位"}
    # 3) 外部覆盖优先，其次内置种子库（最长子串优先）
    for d in _overrides() + _SORTED_LIB:
        if d["match"] in a:
            cat = d.get("category", "著名游资")
            return {"category": cat, "seat_name": d.get("seat_name", d["match"]),
                    "tier": d.get("tier", ""), "note": d.get("note", "")}
    # 4) 兜底
    return {"category": "普通", "seat_name": "", "tier": "", "note": ""}


def is_institution(agency: Optional[str]) -> bool:
    """是否为机构席位（确定性）。"""
    return match_seat(agency)["category"] == "机构"


def is_famous_hotmoney(agency: Optional[str]) -> bool:
    """是否为著名游资席位（命中身份库的游资，不含量化/北向）。"""
    m = match_seat(agency)
    return m["category"] == "著名游资" and bool(m["seat_name"])


def library_size() -> dict:
    return {"seed": len(SEAT_LIBRARY), "override": len(_overrides())}


if __name__ == "__main__":
    samples = [
        "机构专用", "沪股通专用", "深股通专用",
        "中信证券股份有限公司上海溧阳路证券营业部",
        "国盛证券有限责任公司宁波桑田路证券营业部",
        "东方财富证券股份有限公司拉萨团结路第二证券营业部",
        "华鑫证券有限责任公司上海分公司",
        "国泰君安证券股份有限公司上海江苏路证券营业部",
        "华鑫证券有限责任公司上海宛平南路证券营业部",
        "招商证券股份有限公司深圳福民路证券营业部",
    ]
    for s in samples:
        m = match_seat(s)
        print(f"{m['category']:>5} | {m['tier'] or '-':>1} | {m['seat_name'] or '—':<22} | {s}")
    print("库规模:", library_size())
