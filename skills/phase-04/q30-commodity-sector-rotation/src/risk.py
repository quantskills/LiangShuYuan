"""全组合名义、方向和保证金静态限额；并非真实经纪商可用资金确认。"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Mapping

from .rotation import Bar, Contract


@dataclass(frozen=True)
class Exposure:
    gross_ratio: float
    abs_net_ratio: float
    margin_ratio: float
    leg_ratios: dict[str, float]
    sector_gross_ratios: dict[str, float]
    sector_abs_net_ratios: dict[str, float]
    breaches: tuple[str, ...]


def assess_risk(positions: Mapping[str, int], bars: Mapping[str, Bar],
                contracts: Mapping[str, Contract], margins: Mapping[str, float],
                equity: float, *, price_field: str = "day_session_open",
                max_gross: float = 1, max_net: float = .10,
                max_margin: float = .35, max_leg: float = .25,
                max_sector_gross: float = .40, max_sector_net: float = .05) -> Exposure:
    """只接受已有来源的价格/真实乘数/逐期更严保证金；缺一即报错。"""
    if not isfinite(equity) or equity <= 0 or price_field not in ("day_session_open", "settlement"):
        raise ValueError("权益或估值时点无效")
    caps = (max_gross, max_net, max_margin, max_leg, max_sector_gross, max_sector_net)
    if any(not isfinite(cap) or cap <= 0 or cap > 1 for cap in caps):
        raise ValueError("风控阈值非法")
    gross = net = required = 0.0
    legs: dict[str, float] = {}
    boards_gross: dict[str, float] = {}
    boards_net: dict[str, float] = {}
    for symbol, lots in sorted(positions.items()):
        if type(lots) is not int:
            raise ValueError("风控手数必须是整数")
        if lots == 0:
            continue
        if symbol not in bars or symbol not in contracts or symbol not in margins:
            raise ValueError(f"风控缺合约行情/乘数/逐期保证金 {symbol}")
        bar, contract, rate = bars[symbol], contracts[symbol], margins[symbol]
        if (bar.symbol != symbol or contract.symbol != symbol or isinstance(rate, bool)
                or not isinstance(rate, (int, float)) or not isfinite(rate) or not 0 < rate <= 1):
            raise ValueError(f"风控合约/保证金参数非法 {symbol}")
        price = getattr(bar, price_field)
        if not isfinite(price) or price <= 0:
            raise ValueError("风控价格无效")
        notional = lots * contract.multiplier * price / equity
        legs[symbol] = abs(notional)
        gross += abs(notional)
        net += notional
        required += abs(notional) * rate
        board = contract.sector
        boards_gross[board] = boards_gross.get(board, 0.0) + abs(notional)
        boards_net[board] = boards_net.get(board, 0.0) + notional
    breaches = []
    epsilon = 1e-12
    if gross > max_gross + epsilon: breaches.append("GLOBAL_GROSS")
    if abs(net) > max_net + epsilon: breaches.append("GLOBAL_NET")
    if required > max_margin + epsilon: breaches.append("GLOBAL_MARGIN")
    breaches.extend(f"LEG:{symbol}" for symbol, ratio in legs.items() if ratio > max_leg + epsilon)
    breaches.extend(f"SECTOR_GROSS:{board}" for board, ratio in sorted(boards_gross.items())
                    if ratio > max_sector_gross + epsilon)
    breaches.extend(f"SECTOR_NET:{board}" for board, ratio in sorted(boards_net.items())
                    if abs(ratio) > max_sector_net + epsilon)
    return Exposure(gross, abs(net), required, legs, boards_gross,
                    {board: abs(ratio) for board, ratio in boards_net.items()}, tuple(breaches))
