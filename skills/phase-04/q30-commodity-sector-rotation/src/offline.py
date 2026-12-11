"""纯离线周频研究回测：只消费调用方提供的逐期真实合约/PandaData 派生输入。

运行 ≠ 证明历史板块/费用发布日期真实；没有官方平台要求。缺规则或分钟执行量时拒绝计算。
"""
from __future__ import annotations

from datetime import datetime
from math import floor, sqrt
from statistics import mean, median, stdev
from typing import Mapping, Sequence

from .baselines import directional_momentum_candidates, equal_weight_candidates, placebo_pairs
from .coverage import assess_coverage
from .ledger import DayInput, LedgerRow, run_scenario
from .reference_rules import resolve_rules
from .rotation import Bar, Contract, Fee, size_neutral_pair
from .sector import SectorMembership, membership_asof, rank_pairs
from .signal import DominantRecord, Signal, signal_at


def minute_execution_volumes(rows: Sequence[Mapping[str, str]]) -> dict[tuple[str, str], float]:
    """仅聚合当地日盘 [09:00,09:05) 的真实合约分钟量，非全日量。"""
    result: dict[tuple[str, str], float] = {}
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        day, symbol, stamp = (row[k] for k in ("trading_date", "symbol", "datetime"))
        actual = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
        if actual.strftime("%Y%m%d") != day or not symbol:
            raise ValueError("分钟交易日/日历日/合约错配，不可混用夜盘")
        value = float(row["volume"])
        if not 0 <= value < float("inf"):
            raise ValueError("分钟成交量非法")
        key = day, symbol, stamp
        if key in seen:
            raise ValueError("重复合约分钟行")
        seen.add(key)
        if "09:00:00" <= stamp[11:] < "09:05:00":
            pair = day, symbol
            result[pair] = result.get(pair, 0.0) + value
    return result


def _daily_bars(daily: Sequence[Mapping[str, str]]) -> tuple[list[str], dict[str, dict[str, Bar]]]:
    by_date: dict[str, dict[str, Bar]] = {}
    for row in daily:
        day, symbol = row["date"], row["symbol"]
        bars = by_date.setdefault(day, {})
        if symbol in bars:
            raise ValueError(f"重复日线合约 {day}/{symbol}")
        bars[symbol] = Bar(symbol, day, *(float(row[k]) for k in
            ("settlement", "pre_settlement", "day_session_open", "volume",
             "open_interest", "limit_up", "limit_down")))
    return sorted(by_date), by_date


def _metrics(rows: Sequence[LedgerRow], starting: float) -> dict:
    if not rows:
        raise ValueError("没有 OOS 账本")
    returns = [r.net_pnl / r.equity_before for r in rows]
    average = mean(returns)
    deviation = stdev(returns) if len(returns) > 1 else 0.0
    peak = starting
    worst = 0.0
    for row in rows:
        peak = max(peak, row.equity_after)
        worst = min(worst, row.equity_after / peak - 1)
    return {"initial_equity": starting, "ending_equity": rows[-1].equity_after,
            "total_return": rows[-1].equity_after / starting - 1,
            "annualized_return_252": (rows[-1].equity_after / starting) ** (252 / len(rows)) - 1,
            "sharpe_252_rf0": average / deviation * sqrt(252) if deviation else None,
            "max_drawdown": worst, "fee_total": sum(r.fee for r in rows),
            "slippage_total": sum(r.slippage for r in rows),
            "rejected_baskets": sum(r.rejected is not None for r in rows),
            "oos_days": len(rows), "trade_lots": sum(sum(abs(r.actual_positions.get(s, 0) - r.old_positions.get(s, 0))
                                        for s in set(r.old_positions) | set(r.actual_positions))
                                        for r in rows)}


def research_backtest(daily: Sequence[Mapping[str, str]], dominant_rows: Sequence[Mapping[str, str]],
                      membership_rows: Sequence[Mapping[str, str]], fee_rows: Sequence[Mapping[str, str]],
                      contract_rows: Sequence[Mapping[str, str]], minute_rows: Sequence[Mapping[str, str]],
                      *, sectors: Sequence[str], oos_start: str, initial_equity: float = 10_000_000,
                      placebos: int = 1000, seed: int = 20261027) -> dict:
    """三板块、252 OOS、周五决策下周首日执行，同引擎比较中性/多头/方向/安慰剂。

    入参应由 PandaData 原始文件与可核验历史发布时间提供；日期等语义**不自证**。
    """
    if len(sectors) < 3 or len(set(sectors)) != len(sectors) or not 1 <= placebos <= 1000:
        raise ValueError("至少三个固定板块，安慰剂 1..1000")
    dates, all_bars = _daily_bars(daily)
    if len(dates) < 313 or oos_start not in dates or dates.index(oos_start) < 61 or len(dates) - dates.index(oos_start) < 252:
        raise ValueError("须至少61日暖机加252日 OOS，且 OOS 起点在共同交易日中")
    memberships = [SectorMembership(**{k: row[k] for k in
        ("underlying_symbol", "exchange", "sector", "effective_from", "effective_to", "available_at", "source_id")})
        for row in membership_rows]
    mains = [DominantRecord(row["symbol"].split(".")[-1], row["underlying_symbol"], row["date"],
                            row["symbol"], row["available_at"], row["source_id"])
             for row in dominant_rows]
    if not memberships or not mains:
        raise ValueError("缺点时板块/主力历史")
    settlement = {(bar.symbol, day): bar.settlement for day, bars in all_bars.items() for bar in bars.values()}
    coverage = assess_coverage(dates, oos_start, memberships, mains, settlement, sectors)
    if not coverage["structural_coverage_pass"]:
        raise ValueError(f"结构覆盖未通过: {coverage['issues']}")
    scheduled: dict[str, Signal] = {}
    for week in coverage["weekly_matrix"]:
        t = week["decision_date"]
        signal = signal_at(dates, dates.index(t), memberships, mains, settlement, sectors)
        scheduled[signal.execution_date] = signal
    minutes = minute_execution_volumes(minute_rows)
    symbol_underlying: dict[str, tuple[str, str]] = {}
    for row in mains:
        key = row.exchange, row.underlying_symbol
        if row.symbol in symbol_underlying and symbol_underlying[row.symbol] != key:
            raise ValueError("相同合约对应多个品种")
        symbol_underlying[row.symbol] = key
    started = dates.index(oos_start)
    contracts: dict[str, Contract] = {}
    days: list[DayInput] = []
    margins: dict[str, dict[str, float]] = {}
    for index in range(started, len(dates)):
        date, known = dates[index], dates[index - 1]
        bars = all_bars[date]
        members = membership_asof(memberships, date, known)
        rule_margins: dict[str, float] = {}
        fees: dict[str, Fee] = {}
        for symbol, bar in bars.items():
            if symbol not in symbol_underlying:
                continue
            rules = resolve_rules(fee_rows, contract_rows, symbol=symbol, trade_date=date, decided_at=known)
            key = symbol_underlying[symbol]
            group = members.get(key)
            if not group:
                raise ValueError(f"合约缺已知历史板块 {date}/{symbol}")
            contract = Contract(symbol, key[1], rules.multiplier, rules.tick_size, group)
            prior = contracts.get(symbol)
            if prior is not None and prior != contract:
                raise ValueError(f"合约乘数/tick/板块变更须更细粒度事件模型 {symbol}")
            contracts[symbol] = contract
            fees[symbol] = rules.fee
            rule_margins[symbol] = rules.margin_rate
        margins[date] = rule_margins
        days.append(DayInput(date, {}, bars, fees,
                             {s: v for (d, s), v in minutes.items() if d == date}))

    def median_volume(symbol: str, decision_date: str) -> float:
        i = dates.index(decision_date)
        sample = [all_bars[d][symbol].volume for d in dates[i - 19:i + 1]
                  if symbol in all_bars[d]]
        return median(sample) if len(sample) == 20 else 0.0

    # 研究比较使用同一日报价、同一逐期费用与容量、相同初始权益；不得用 0 费或连续价。
    signal_plan: dict[str, dict] = {}
    for j, (execute, sig) in enumerate(scheduled.items()):
        members = membership_asof(memberships, execute, sig.decision_date)
        signal_plan[execute] = {
            "signal": sig, "members": members,
            "equal": equal_weight_candidates(members, sig.scores, sectors),
            "direction": directional_momentum_candidates(members, sig.scores, sectors),
            "placebo": placebo_pairs(members, sig.scores, sectors,
                                      replications=placebos, seed=seed + j * 1009)}

    def simulate(branch: str, placebo_id: int = 0, slippage_ticks: int = 1) -> list[LedgerRow]:
        def choose(day: DayInput, equity: float, old: Mapping[str, int]) -> dict[str, int]:
            if day.date not in signal_plan:
                return dict(old)
            plan = signal_plan[day.date]
            sig: Signal = plan["signal"]
            pairs = sig.pairs if branch == "strategy" else plan["placebo"][placebo_id]
            desired: dict[str, int] = {}
            for board in sectors:
                if branch in ("strategy", "placebo"):
                    pair = pairs[board]
                    if pair is None:
                        continue
                    lkey, skey = pair
                    ls, ss = sig.execution_contracts[lkey], sig.execution_contracts[skey]
                    if ls not in day.bars or ss not in day.bars:
                        raise ValueError("执行合约缺当天真实价格")
                    ql, qs = size_neutral_pair(.8 * equity, len(sectors), day.bars[ls], day.bars[ss],
                                               contracts[ls], contracts[ss],
                                               margin_long=margins[day.date][ls],
                                               margin_short=margins[day.date][ss],
                                               historical_median_long=median_volume(ls, sig.decision_date),
                                               historical_median_short=median_volume(ss, sig.decision_date))
                    if ql and qs:
                        desired[ls], desired[ss] = ql, qs
                else:
                    keys = (plan["equal"][board] if branch == "equal" else
                            (() if plan["direction"][board] is None else (plan["direction"][board],)))
                    for key in keys:
                        symbol = sig.execution_contracts[key]
                        if symbol not in day.bars:
                            raise ValueError("多头控制组执行合约缺当天真实价格")
                        budget = .8 * equity / len(sectors) / len(keys) if branch == "equal" else .20 * equity
                        limit = floor(median_volume(symbol, sig.decision_date) * .01)
                        lots = min(floor(budget / (day.bars[symbol].day_session_open * contracts[symbol].multiplier)), limit)
                        if lots:
                            desired[symbol] = lots
            for symbol in set(old) | set(desired):
                if old.get(symbol, 0) != desired.get(symbol, 0) and (day.date, symbol) not in minutes:
                    raise ValueError(f"缺目标执行时段真实分钟量 {day.date}/{symbol}")
            return desired
        return run_scenario(days, initial_equity=initial_equity, contracts=contracts,
                            slippage_ticks=slippage_ticks, risk_margins_by_date=margins,
                            risk_mode="neutral" if branch in ("strategy", "placebo") else "directional",
                            choose_target=choose)

    outputs = {branch: simulate(branch) for branch in ("strategy", "equal", "direction")}
    placebo_metrics = [_metrics(simulate("placebo", i), initial_equity) for i in range(placebos)]
    base_return = _metrics(outputs["strategy"], initial_equity)["total_return"]
    placebo_returns = [m["total_return"] for m in placebo_metrics]
    stress = {str(ticks): _metrics(simulate("strategy", slippage_ticks=ticks), initial_equity)
              for ticks in (2, 4)}
    return {"classification": "offline_research_conditional_on_unverified_upstream_PIT",
            "coverage": coverage,
            "settings": {"sectors": list(sectors), "oos_start": oos_start,
                         "slippage_ticks": 1, "placebos": placebos, "seed": seed,
                         "execution_window": "09:00:00-09:05:00 local daytime", "fee_source_required": "pandadata"},
            "metrics": {branch: _metrics(rows, initial_equity) for branch, rows in outputs.items()},
            "placebo_total_returns": placebo_returns,
            "placebo_median_total_return": median(placebo_returns),
            "placebo_empirical_upper_tail_p": (1 + sum(x >= base_return for x in placebo_returns)) / (placebos + 1),
            "slippage_stress_ticks_2_4": stress,
            "ledger": outputs}
