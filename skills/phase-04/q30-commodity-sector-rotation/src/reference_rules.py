"""仅消费上游已认证的 PandaData 版本化期货费用和合约规则。

本模块不拉取数据，也不证明 vendor/source_id、历史公布时点或 fee_unit 真实。
对下一日开盘执行，只看决策时已知的规则，匹配完整合约代码且不自动退化到品种费率。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Iterable, Mapping

from .rotation import Fee


@dataclass(frozen=True)
class ResolvedRules:
    fee: Fee
    tick_size: float
    multiplier: float
    margin_rate: float
    fee_source_id: str
    contract_source_id: str


def _day(text: str) -> str:
    if not isinstance(text, str) or len(text) != 8:
        raise ValueError("日期须为 YYYYMMDD")
    try:
        if datetime.strptime(text, "%Y%m%d").strftime("%Y%m%d") != text:
            raise ValueError("日期非法")
    except ValueError as exc:
        raise ValueError(f"无效日期: {text}") from exc
    return text


def _number(row: Mapping[str, str], key: str, *, strictly_positive: bool = False) -> float:
    try:
        value = float(row[key])
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"规则缺失或非法数字: {key}") from exc
    if not isfinite(value) or (value <= 0 if strictly_positive else value < 0):
        raise ValueError(f"规则数字不满足正值要求: {key}")
    return value


def _select(rows: Iterable[Mapping[str, str]], symbol: str, trade_date: str,
            decided_at: str) -> Mapping[str, str]:
    eligible = []
    for row in rows:
        if row.get("symbol_or_underlying") != symbol:
            continue  # 不暗中使用某个品种的费率给不同合约
        begin, end, published = (_day(row.get(k, "")) for k in
                                 ("effective_from", "effective_to", "available_at"))
        if not begin < end or not row.get("source_id"):
            raise ValueError("规则版本或来源 ID 不合法")
        if begin <= trade_date < end and published <= decided_at:
            eligible.append(row)
    if len(eligible) != 1:
        raise ValueError(f"合约 {symbol} 在执行日 {trade_date} 缺决策时已知的唯一规则版本: {len(eligible)}")
    return eligible[0]


def resolve_rules(fee_rows: Iterable[Mapping[str, str]],
                  contract_rows: Iterable[Mapping[str, str]], *,
                  symbol: str, trade_date: str, decided_at: str) -> ResolvedRules:
    """交易日规则；要求上游认证费用/板块/PIT，函数本身仅为拒绝缺数的消费者。"""
    if not symbol or _day(decided_at) >= _day(trade_date):
        raise ValueError("下一日开盘执行必须使用更早决策日与完整合约代码")
    fee = _select(fee_rows, symbol, trade_date, decided_at)
    rule = _select(contract_rows, symbol, trade_date, decided_at)
    unit = fee.get("fee_unit")
    if unit not in ("per_lot", "notional_rate"):
        raise ValueError("手续费单位无效")
    tick = _number(fee, "tick_size", strictly_positive=True)
    multiplier = _number(rule, "contract_multiplier", strictly_positive=True)
    margin = _number(rule, "margin_rate", strictly_positive=True)
    if margin > 1:
        raise ValueError("保证金率大于 1")
    return ResolvedRules(
        Fee(unit, _number(fee, "fee_open"), _number(fee, "fee_close"),
            _number(fee, "fee_close_today")), tick, multiplier, margin,
        fee["source_id"], rule["source_id"])
