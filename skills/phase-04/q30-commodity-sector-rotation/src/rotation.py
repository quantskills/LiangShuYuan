"""离线研究核心；所有结果都须经数据与平台闸门，不能冒充官方回测。

只使用原始真实合约价格；不得输入复权连续合约来结算现金损益。
"""
from __future__ import annotations

from dataclasses import dataclass
from math import floor, isfinite, log, sqrt
from statistics import stdev
from typing import Mapping, Sequence


@dataclass(frozen=True)
class Contract:
    symbol: str
    underlying: str
    multiplier: float
    tick_size: float
    sector: str

    def __post_init__(self) -> None:
        if not self.symbol or not self.underlying or not self.sector:
            raise ValueError("合约/品种/板块不可为空")
        if not all(isfinite(x) and x > 0 for x in (self.multiplier, self.tick_size)):
            raise ValueError("乘数和 tick_size 必须是有来源的正数")


@dataclass(frozen=True)
class Bar:
    symbol: str
    date: str  # YYYYMMDD，必须在上游转换为真实交易日
    settlement: float
    pre_settlement: float
    day_session_open: float
    volume: float
    open_interest: float
    limit_up: float
    limit_down: float

    def __post_init__(self) -> None:
        if len(self.date) != 8 or not self.date.isdigit():
            raise ValueError("date 应为 YYYYMMDD")
        prices = (self.settlement, self.pre_settlement, self.day_session_open,
                  self.limit_up, self.limit_down)
        if not all(isfinite(x) and x > 0 for x in prices):
            raise ValueError("缺失或非法价格：不可静默填充")
        if not all(isfinite(x) and x >= 0 for x in (self.volume, self.open_interest)):
            raise ValueError("成交量和持仓量不可为负或非有限数")
        if self.limit_down > self.limit_up:
            raise ValueError("涨跌停界颠倒")


@dataclass(frozen=True)
class Fee:
    """显式费率；每手货币金额或按合约名义金额的比例，非 Pandadata 已验证记录。"""
    unit: str
    open: float
    close: float
    close_today: float | None = None

    def __post_init__(self) -> None:
        if self.unit not in ("per_lot", "notional_rate"):
            raise ValueError("手续费单位必须是 per_lot 或 notional_rate")
        amounts = (self.open, self.close) + (() if self.close_today is None else (self.close_today,))
        if not all(isfinite(x) and x >= 0 for x in amounts):
            raise ValueError("手续费无有效来源时不能用空值/负数占位")

    def charge(self, lots: int, price: float, multiplier: float, kind: str) -> float:
        if kind not in ("open", "close", "close_today"):
            raise ValueError("未知开平类型")
        rate = getattr(self, kind)
        if rate is None:
            raise ValueError("缺平今费，不得默认为平仓费")
        if lots < 0 or price <= 0:
            raise ValueError("手数/成交价非法")
        return lots * rate * (1 if self.unit == "per_lot" else price * multiplier)


def lagged_contract_returns(
    dates: Sequence[str],
    selected_asof: Mapping[str, str],
    settlement: Mapping[tuple[str, str], float],
) -> list[float | None]:
    """s 日收益只取 s-1 日已选定的同一真实合约在两日的结算。

    selected_asof 的生成过程必须另行审计主力发布时间；此函数无法凭映射自证点时。
    """
    if len(set(dates)) != len(dates) or list(dates) != sorted(dates):
        raise ValueError("交易日期必须唯一且升序")
    result: list[float | None] = [None] * len(dates)
    for j in range(1, len(dates)):
        symbol = selected_asof.get(dates[j - 1])
        p0 = settlement.get((symbol, dates[j - 1])) if symbol else None
        p1 = settlement.get((symbol, dates[j])) if symbol else None
        if p0 is None or p1 is None:
            continue
        if not isfinite(p0) or not isfinite(p1) or p0 <= 0 or p1 <= 0:
            raise ValueError("真实合约结算非法")
        result[j] = p1 / p0 - 1
    return result


def score_at(returns: Sequence[float | None], end: int, lookback: int = 60) -> float | None:
    if lookback < 20 or end + 1 < lookback:
        return None
    sample = returns[end - lookback + 1:end + 1]
    if len(sample) != lookback or any(x is None or not isfinite(x) or x <= -1 for x in sample):
        return None
    vol_sample = sample[-20:]
    sigma = stdev(vol_sample) * sqrt(252)
    if sigma == 0:
        return None
    return sum(log(1 + x) for x in sample) / max(sigma, 0.05)


def size_neutral_pair(
    equity: float, boards: int, long_bar: Bar, short_bar: Bar,
    long_contract: Contract, short_contract: Contract,
    *, margin_long: float, margin_short: float,
    historical_median_long: float, historical_median_short: float,
    max_volume_fraction: float = 0.01,
) -> tuple[int, int]:
    """只返回 (+多头手数,-空头手数)，不把不能交易的一腿重新分摊。"""
    if boards < 1 or equity <= 0 or not isfinite(equity):
        raise ValueError("资金或板块数非法")
    if long_bar.symbol != long_contract.symbol or short_bar.symbol != short_contract.symbol:
        raise ValueError("价格/乘数合约错配")
    if any(not isfinite(x) or x <= 0 or x > 1 for x in (margin_long, margin_short)):
        raise ValueError("保证金率不合法")
    if any(not isfinite(x) or x < 0 for x in (historical_median_long, historical_median_short)):
        raise ValueError("前一日可知的历史成交中位数缺失/非法")
    if not 0 < max_volume_fraction <= 1:
        raise ValueError("成交参与率非法")
    per_leg = equity / (2 * boards)
    l_value = long_bar.day_session_open * long_contract.multiplier
    s_value = short_bar.day_session_open * short_contract.multiplier
    l = min(floor(per_leg / l_value), floor(historical_median_long * max_volume_fraction))
    s = min(floor(per_leg / s_value), floor(historical_median_short * max_volume_fraction))
    while l and s:
        nl, ns = l * l_value, s * s_value
        gross = (nl + ns) / equity
        net = abs(nl - ns) / equity
        margin = (nl * margin_long + ns * margin_short) / equity
        if gross <= min(1 / boards, 0.40) + 1e-12 and net <= 0.05 + 1e-12 and margin <= 0.35 + 1e-12:
            return l, -s
        # 收缩较大名义敞口的一侧；确定性，不增加另一腿填缺口。
        if nl >= ns:
            l -= 1
        else:
            s -= 1
    return 0, 0


def settle_day(
    old_positions: Mapping[str, int], new_positions: Mapping[str, int],
    bars: Mapping[str, Bar], contracts: Mapping[str, Contract],
    fees: Mapping[str, Fee], *, slippage_ticks: float,
    execution_volume: Mapping[str, float] | None = None,
    opening_lots: Mapping[str, Mapping[str, int]] | None = None,
    max_execution_participation: float = 0.05,
    trading_enabled: bool = True,
) -> tuple[float, float, float]:
    """以日盘开盘 O 作**假设的**成交基价，计算 (净 PnL, 手续费, 滑点)。

    execution_volume 必须来自目标执行时段，而不是全日成交量；它仍不足以证明
    报价形成后本策略能以开盘价成交。本函数只能作离线情景，不是成交确认。
    对新旧仓同号的绝对数量差识别开/平；跨零时先平旧仓再开新仓。
    任何平旧仓均需校对手数与旧仓开仓日期；本单次日调仓模型不支持
    今日先开再平的平今情形，遇到同日旧仓须拒绝，不能误收普通平仓费。
    强平等实际规则仍由上游适配器判断；不可把交易拒绝解释为自动清仓。
    """
    if slippage_ticks < 0 or not isfinite(slippage_ticks):
        raise ValueError("滑点 tick 数非法")
    if not isfinite(max_execution_participation) or not 0 < max_execution_participation <= 1:
        raise ValueError("执行时段容量上限非法")
    pnl = fee_total = slip_total = 0.0
    for symbol in sorted(set(old_positions) | set(new_positions)):
        old, new = old_positions.get(symbol, 0), new_positions.get(symbol, 0)
        if type(old) is not int or type(new) is not int:
            raise ValueError("持仓必须为整手")
        if symbol not in bars or symbol not in contracts:
            raise ValueError("持仓合约缺行情/乘数，停止估值")
        bar, contract = bars[symbol], contracts[symbol]
        if bar.symbol != symbol or contract.symbol != symbol:
            raise ValueError("合约代码错配")
        if not trading_enabled and old != new:
            raise ValueError("不可交易日不能悄悄改变仓位")
        if old != new and symbol not in fees:
            raise ValueError("缺手续费版本，不能计算净收益")
        if old == new:  # 不依赖开盘价的盘中可成交性，但要求结算完整
            pnl += old * contract.multiplier * (bar.settlement - bar.pre_settlement)
            continue
        o = bar.day_session_open
        observed_volume = None if execution_volume is None else execution_volume.get(symbol)
        if (not bar.limit_down < o < bar.limit_up or observed_volume is None
                or not isfinite(observed_volume) or observed_volume <= 0):
            raise ValueError("停板/缺执行时段成交量/无量时不能默认执行仓位变更")
        if abs(new - old) > observed_volume * max_execution_participation:
            raise ValueError("执行时段参与率超限，无法按计划成交")
        if (o - slippage_ticks * contract.tick_size < bar.limit_down
                or o + slippage_ticks * contract.tick_size > bar.limit_up):
            raise ValueError("滑点后成交价越过涨跌停板")
        if old * new > 0:
            n_close = max(0, abs(old) - abs(new))
        else:
            n_close = abs(old)
        n_open = abs(new - old) - n_close
        if n_close:
            lots = None if opening_lots is None else opening_lots.get(symbol)
            if not lots or any(type(q) is not int or q <= 0 for q in lots.values()) or sum(lots.values()) != abs(old):
                raise ValueError("缺旧仓开仓日期/手数，不能确定平今或普通平仓费")
            if any(len(day) != 8 or not day.isdigit() or day >= bar.date for day in lots):
                raise ValueError("同日旧仓平今/未来开仓日不受日度撮合支持")
        fee = fees[symbol]
        fee_total += fee.charge(n_close, o, contract.multiplier, "close")
        fee_total += fee.charge(n_open, o, contract.multiplier, "open")
        slip_total += abs(new - old) * contract.multiplier * contract.tick_size * slippage_ticks
        pnl += contract.multiplier * (old * (o - bar.pre_settlement)
                                      + new * (bar.settlement - o))
    return pnl - fee_total - slip_total, fee_total, slip_total
