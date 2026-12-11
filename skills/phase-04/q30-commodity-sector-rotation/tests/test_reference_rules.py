"""合成规则测试，只验证消费者行为；数值不代表 PandaData 实际费用。"""
from copy import deepcopy

import pytest

from src.reference_rules import resolve_rules


FEE = {"symbol_or_underlying": "A2509.DCE", "effective_from": "20250101",
       "effective_to": "20260101", "available_at": "20250101", "source_id": "SYNTHETIC_FEE",
       "fee_open": "1", "fee_close": "1.2", "fee_close_today": "2", "fee_unit": "per_lot",
       "tick_size": "1"}
RULE = {"symbol_or_underlying": "A2509.DCE", "effective_from": "20250101",
        "effective_to": "20260101", "available_at": "20250101", "source_id": "SYNTHETIC_RULE",
        "contract_multiplier": "10", "margin_rate": ".2"}


def resolve(fees=None, rules=None, **kw):
    return resolve_rules([FEE] if fees is None else fees, [RULE] if rules is None else rules,
                         symbol=kw.pop("symbol", "A2509.DCE"), trade_date=kw.pop("trade_date", "20250702"),
                         decided_at=kw.pop("decided_at", "20250701"), **kw)


def test_exact_contract_and_fee_units():
    result = resolve()
    assert result.fee.charge(2, 4000, result.multiplier, "close_today") == 4
    assert result.tick_size == 1 and result.margin_rate == .2
    assert result.fee_source_id == "SYNTHETIC_FEE"
    with pytest.raises(ValueError, match="缺决策时已知"):
        resolve(symbol="A2511.DCE")


def test_future_publication_and_interval_refuse_trade():
    fees = [dict(FEE, available_at="20250702")]
    with pytest.raises(ValueError, match="缺决策时已知"):
        resolve(fees=fees)
    with pytest.raises(ValueError, match="缺决策时已知"):
        resolve(trade_date="20260101")
    with pytest.raises(ValueError, match="更早决策日"):
        resolve(decided_at="20250702")


def test_overlaps_and_missing_fee_components_fail_closed():
    with pytest.raises(ValueError, match="唯一规则版本: 2"):
        resolve(fees=[FEE, dict(FEE, source_id="SYNTHETIC_REVISION")])
    for column, value in (("fee_close_today", ""), ("tick_size", "0"),
                          ("fee_open", "nan"), ("fee_unit", "mystery")):
        fee = deepcopy(FEE)
        fee[column] = value
        with pytest.raises(ValueError):
            resolve(fees=[fee])


def test_no_implicit_underlying_fallback_or_unaudited_margin():
    with pytest.raises(ValueError, match="缺决策时已知"):
        resolve(fees=[dict(FEE, symbol_or_underlying="A")])
    with pytest.raises(ValueError, match="大于 1"):
        resolve(rules=[dict(RULE, margin_rate="1.1")])
    with pytest.raises(ValueError, match="来源 ID"):
        resolve(rules=[dict(RULE, source_id="")])
