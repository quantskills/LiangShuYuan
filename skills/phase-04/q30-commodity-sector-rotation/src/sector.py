"""点时成员的保守消费者；调用方仍须认证 Pandadata 原始发布历史。"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Iterable, Mapping


@dataclass(frozen=True)
class SectorMembership:
    underlying_symbol: str
    exchange: str
    sector: str
    effective_from: str
    effective_to: str  # 左闭右开
    available_at: str  # 最早被观察到的 YYYYMMDD 日期；未知时必须拒绝
    source_id: str

    def __post_init__(self):
        if not all((self.underlying_symbol, self.exchange, self.sector,
                    self.effective_from, self.effective_to,
                    self.available_at, self.source_id)):
            raise ValueError("缺点时成分字段/可用日/来源 ID")
        for d in (self.effective_from, self.effective_to, self.available_at):
            if len(d) != 8 or not d.isdigit():
                raise ValueError("成员有效/可用日必须为 YYYYMMDD")
        if self.effective_from >= self.effective_to:
            raise ValueError("成员的左闭右开区间非法")


def membership_asof(records: Iterable[SectorMembership],
                    effective_date: str, known_at: str) -> dict[tuple[str, str], str]:
    """只接受在 known_at 前已发布、effective_date 有效的唯一历史成员。"""
    if len(effective_date) != 8 or len(known_at) != 8:
        raise ValueError("日期格式非法")
    result: dict[tuple[str, str], str] = {}
    for item in records:
        if item.effective_from <= effective_date < item.effective_to:
            if item.available_at > known_at:
                continue  # 晚公布修订不可覆盖当时已知版本
            key = (item.exchange, item.underlying_symbol)
            if key in result:
                raise ValueError(f"相同品种在调仓日存在重叠板块版本：{key}")
            result[key] = item.sector
    return result


def rank_pairs(members: Mapping[tuple[str, str], str],
               scores: Mapping[tuple[str, str], float | None],
               sectors: Iterable[str], min_qualified: int = 3) -> dict[str, tuple[tuple[str, str], tuple[str, str]] | None]:
    """每板块选最强与最弱；无足够合格品种就现金，不挪用板块预算。"""
    if min_qualified < 3:
        raise ValueError("最低合格品种数不可低于 3")
    result = {}
    sector_list = list(sectors)
    if len(set(sector_list)) != len(sector_list):
        raise ValueError("重复板块预算")
    for sector in sector_list:
        eligible = [(key, scores[key]) for key, sec in members.items()
                    if sec == sector and key in scores and scores[key] is not None]
        if any(not isfinite(score) for _, score in eligible):
            raise ValueError("板块分数无效")
        eligible.sort(key=lambda pair: (-pair[1], pair[0][0], pair[0][1]))
        result[sector] = (eligible[0][0], eligible[-1][0]) if len(eligible) >= min_qualified else None
    return result
