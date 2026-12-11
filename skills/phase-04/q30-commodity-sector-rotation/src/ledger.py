"""单次日盘调仓的离线情景账本；严禁将假设成交记为 QuantStudio 成交。

交易 basket 假定原子拒绝：一腿在预检查不合格则所有新交易不发生、旧仓
原封不动按真实合约结算盯市。交易所不保证 basket 原子性；只有真实平台
逐笔与当时盘口可证实时才能从这个情景升级为正式回测。
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isclose, isfinite
from typing import Callable, Mapping, Sequence

from .rotation import Bar, Contract, Fee, settle_day
from .risk import Exposure, assess_risk

REJECTABLE = ("停板/缺执行时段成交量/无量", "执行时段参与率超限", "滑点后成交价越过涨跌停板")


@dataclass(frozen=True)
class DayInput:
    date: str
    desired: Mapping[str, int]
    bars: Mapping[str, Bar]
    fees: Mapping[str, Fee]
    execution_volume: Mapping[str, float] | None = None


@dataclass(frozen=True)
class LedgerRow:
    date: str
    equity_before: float
    equity_after: float
    net_pnl: float
    fee: float
    slippage: float
    old_positions: dict[str, int]
    desired_positions: dict[str, int]
    actual_positions: dict[str, int]
    rejected: str | None
    post_settlement_risk: Exposure | None  # None = 未提供可信保证金，不是已通过风险检查


def _update_open_lots(open_lots: dict[str, dict[str, int]], old: Mapping[str, int],
                      new: Mapping[str, int], date: str) -> None:
    for symbol in sorted(set(old) | set(new)):
        before, after = old.get(symbol, 0), new.get(symbol, 0)
        if before == after:
            continue
        if before * after <= 0:
            open_lots.pop(symbol, None)
            if after:
                open_lots[symbol] = {date: abs(after)}
            continue
        if abs(after) > abs(before):
            lots = open_lots.setdefault(symbol, {})
            lots[date] = lots.get(date, 0) + abs(after) - abs(before)
        else:
            remaining = abs(before) - abs(after)
            lots = open_lots[symbol]
            for opened in sorted(list(lots)):
                closed = min(remaining, lots[opened])
                lots[opened] -= closed
                remaining -= closed
                if lots[opened] == 0:
                    del lots[opened]
                if remaining == 0:
                    break
            if remaining:
                raise AssertionError("成交簿 FIFO 手数不守恒")
            if not lots:
                del open_lots[symbol]


def run_scenario(days: Sequence[DayInput], *, initial_equity: float,
                 contracts: Mapping[str, Contract], slippage_ticks: float = 1,
                 risk_margins_by_date: Mapping[str, Mapping[str, float]] | None = None,
                 risk_mode: str = "neutral",
                 choose_target: Callable[[DayInput, float, Mapping[str, int]], Mapping[str, int]] | None = None) -> list[LedgerRow]:
    """单日一笔组合目标；硬数据错误终止，限价/量拒单记账并继续盯市。

    risk_margins_by_date 为逐日历史有效且有证据的更严保证金输入；缺该参数
    的账本不执行风险认证且 risk=None，绝不解释为保证金检查通过。
    """
    if risk_mode not in ("neutral", "directional"):
        raise ValueError("未知组合风险模式")
    risk_caps = {} if risk_mode == "neutral" else {"max_net": 1.0, "max_sector_net": .40}
    if not isfinite(initial_equity) or initial_equity <= 0:
        raise ValueError("初始权益非法")
    dates = [day.date for day in days]
    if len(set(dates)) != len(dates) or dates != sorted(dates):
        raise ValueError("交易日重复或无序")
    equity = float(initial_equity)
    positions: dict[str, int] = {}
    open_lots: dict[str, dict[str, int]] = {}
    previous_settlement: dict[str, float] = {}
    rows: list[LedgerRow] = []
    for day in days:
        for symbol, bar in day.bars.items():
            if bar.symbol != symbol or bar.date != day.date:
                raise ValueError(f"行情/交易日错配 {symbol} {day.date}")
        for symbol in positions:
            bar = day.bars.get(symbol)
            if bar is None or not isclose(bar.pre_settlement, previous_settlement[symbol], rel_tol=0, abs_tol=1e-8):
                raise ValueError(f"旧仓前结算与上一日真实结算不连续 {symbol} {day.date}")
        desired = day.desired if choose_target is None else choose_target(day, equity, positions.copy())
        if any(type(q) is not int for q in desired.values()):
            raise ValueError("目标仓位须为整数手")
        target = {s: q for s, q in desired.items() if q != 0}
        old = positions.copy()
        if risk_margins_by_date is not None and day.date not in risk_margins_by_date:
            raise ValueError(f"缺逐日保证金版本 {day.date}")
        margins = None if risk_margins_by_date is None else risk_margins_by_date[day.date]
        if margins is not None:
            candidate = assess_risk(target, day.bars, contracts, margins, equity, **risk_caps)
            if candidate.breaches:
                raise ValueError(f"目标组合全局风控违规：{candidate.breaches}")
        rejection = None
        try:
            pnl, fee, slip = settle_day(old, target, day.bars, contracts, day.fees,
                                        slippage_ticks=slippage_ticks,
                                        opening_lots=open_lots,
                                        execution_volume=day.execution_volume)
        except ValueError as exc:
            if not str(exc).startswith(REJECTABLE):
                raise  # 缺行情/费用/旧仓标识等是硬错误，不能当普通拒单继续出净值
            rejection = str(exc)
            target = old
            pnl, fee, slip = settle_day(old, old, day.bars, contracts, day.fees,
                                        slippage_ticks=slippage_ticks)
        if not isfinite(pnl) or equity + pnl <= 0:
            raise ValueError("权益失效/穿仓，停止情景估值")
        after = equity + pnl
        risk = None
        if margins is not None:
            risk = assess_risk(target, day.bars, contracts, margins, after,
                               price_field="settlement", **risk_caps)
            if risk.breaches:
                raise ValueError(f"结算后风控违规需外部强平模型，停止估值：{risk.breaches}")
        if rejection is None:
            _update_open_lots(open_lots, old, target, day.date)
        rows.append(LedgerRow(day.date, equity, after, pnl, fee, slip,
                              old, dict(desired), dict(target), rejection, risk))
        positions, equity = dict(target), after
        previous_settlement = {symbol: day.bars[symbol].settlement for symbol in positions}
    return rows
