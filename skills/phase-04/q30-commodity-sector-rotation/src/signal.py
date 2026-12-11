"""确定性板块内离线信号：严格晚于信息日执行，无费率时不生成回测。

输入主力映射和行业发布日必须来自可审计的 PandaData 历史；本模块不能验证
该元数据实际上曾在标注的 available_at 日期公布，不能单独作为正式绩效证据。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Iterable, Mapping, Sequence

from .rotation import lagged_contract_returns, score_at
from .sector import SectorMembership, membership_asof, rank_pairs

Key = tuple[str, str]  # (exchange, underlying_symbol)


@dataclass(frozen=True)
class DominantRecord:
    exchange: str
    underlying_symbol: str
    date: str
    symbol: str
    available_at: str  # 若实际发布时间不可证，不能用此结构伪造该字段
    source_id: str

    def __post_init__(self) -> None:
        if not all((self.exchange, self.underlying_symbol, self.symbol, self.source_id)):
            raise ValueError("缺主力合约标识、交易所或来源")
        for value in (self.date, self.available_at):
            try:
                if datetime.strptime(value, "%Y%m%d").strftime("%Y%m%d") != value:
                    raise ValueError("日期格式非法")
            except (TypeError, ValueError) as exc:
                raise ValueError("主力交易日/公布日非法") from exc
        if self.available_at < self.date:
            # 可以公布盘中预选，但这里采用保守的收盘后才能使用模型。
            raise ValueError("本原型不接受声称交易日前已发布的主力合约")


@dataclass(frozen=True)
class Signal:
    decision_date: str
    execution_date: str
    pairs: dict[str, tuple[Key, Key] | None]
    scores: dict[Key, float | None]
    execution_contracts: dict[Key, str]
    reasons: dict[Key, str]


def signal_at(dates: Sequence[str], decision_index: int,
              memberships: Iterable[SectorMembership],
              dominant: Iterable[DominantRecord],
              settlement: Mapping[tuple[str, str], float],
              sectors: Sequence[str]) -> Signal:
    """t 日结算后决策；仅返回 t+1 目标，缺价格/发布证据则该品种不合格。"""
    if len(set(dates)) != len(dates) or list(dates) != sorted(dates):
        raise ValueError("交易日必须升序且唯一")
    if any(datetime.strptime(d, "%Y%m%d").strftime("%Y%m%d") != d for d in dates):
        raise ValueError("无效日历日")
    if decision_index < 60 or decision_index + 1 >= len(dates):
        raise ValueError("需要 61 个结算日期和未来一个可执行交易日")
    if not sectors or len(sectors) != len(set(sectors)):
        raise ValueError("板块列表须非空且不重复")
    t, next_day = dates[decision_index: decision_index + 2]
    records = list(dominant)
    by_key: dict[tuple[str, str, str], DominantRecord] = {}
    for row in records:
        key = (row.exchange, row.underlying_symbol, row.date)
        if key in by_key:
            raise ValueError(f"重复主力记录 {key}")
        by_key[key] = row
    members = membership_asof(memberships, next_day, t)
    scores: dict[Key, float | None] = {}
    executions: dict[Key, str] = {}
    reasons: dict[Key, str] = {}
    for key, sector in sorted(members.items()):
        if sector not in sectors:
            continue
        exchange, underlying = key
        prior_days = dates[decision_index - 60:decision_index]
        selected: dict[str, str] = {}
        for day in prior_days:
            row = by_key.get((exchange, underlying, day))
            if row is None or row.available_at > day:
                break
            selected[day] = row.symbol
        if len(selected) != 60:
            scores[key] = None
            reasons[key] = "MISSING_60_LAGGED_MAIN_CONTRACTS_OR_PUBLICATION"
            continue
        relevant = dates[decision_index - 60: decision_index + 1]
        try:
            returns = lagged_contract_returns(relevant, selected, settlement)
            value = score_at(returns, 60)
        except (ValueError, TypeError) as exc:
            scores[key] = None
            reasons[key] = f"BAD_CONTRACT_SETTLEMENT: {exc}"
            continue
        if value is None or not isfinite(value):
            scores[key] = None
            reasons[key] = "MISSING_60_REAL_CONTRACT_RETURNS_OR_VOLATILITY"
            continue
        target = by_key.get((exchange, underlying, t))
        if target is None or target.available_at > t:
            scores[key] = None
            reasons[key] = "MISSING_EXECUTION_MAIN_CONTRACT_AT_DECISION"
            continue
        scores[key] = value
        executions[key] = target.symbol
    pairs = rank_pairs(members, scores, sectors)
    return Signal(t, next_day, pairs, scores, executions, reasons)
