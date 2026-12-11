"""合成可复算情景：不含官方撮合、真实 PandaData 费率或策略回报。"""
import pytest

from src.ledger import DayInput, run_scenario
from src.rotation import Bar, Contract, Fee

A, B = "A2509.DCE", "B2509.DCE"
CONTRACTS = {x: Contract(x, x[0], 10, 1, "模拟板块") for x in (A, B)}
FEES = {x: Fee("per_lot", 2, 4, 9) for x in (A, B)}


def bar(symbol, day, prior, opening, closing, up=300, down=50):
    return Bar(symbol, day, closing, prior, opening, 1000, 2000, up, down)


def input_days():
    d1, d2, d3 = "20250708", "20250709", "20250710"
    return [
        DayInput(d1, {A: 1}, {A: bar(A, d1, 100, 100, 100)}, FEES, {A: 100}),
        DayInput(d2, {B: 1}, {A: bar(A, d2, 100, 100, 100),
                              B: bar(B, d2, 200, 200, 200)}, FEES, {A: 100, B: 100}),
        DayInput(d3, {B: 1}, {B: bar(B, d3, 200, 201, 203)}, {}, None),
    ]


def test_roll_accounts_cash_per_actual_contract_not_price_splice():
    rows = run_scenario(input_days(), initial_equity=100000, contracts=CONTRACTS)
    assert [r.net_pnl for r in rows] == [-12, -26, 30]
    assert [r.fee for r in rows] == [2, 6, 0]
    assert [r.slippage for r in rows] == [10, 20, 0]
    assert [r.equity_after for r in rows] == [99988, 99962, 99992]
    assert rows[1].actual_positions == {B: 1} and rows[1].rejected is None
    assert all(r.equity_after - r.equity_before == r.net_pnl for r in rows)


def test_rejected_roll_keeps_old_position_and_only_marks_real_contract():
    days = input_days()[:2]
    day = days[1]
    days[1] = DayInput(day.date, day.desired,
                       {A: bar(A, day.date, 100, 120, 102, up=120), B: day.bars[B]},
                       FEES, {A: 100, B: 100})
    rows = run_scenario(days, initial_equity=100000, contracts=CONTRACTS)
    assert rows[1].rejected is not None
    assert rows[1].desired_positions == {B: 1}
    assert rows[1].actual_positions == {A: 1}
    assert (rows[1].net_pnl, rows[1].fee, rows[1].slippage) == (20, 0, 0)
    assert rows[1].equity_after == 100008


def test_missing_fees_are_fatal_not_a_zero_fee_fill():
    days = input_days()
    days[1] = DayInput(days[1].date, days[1].desired, days[1].bars, {}, days[1].execution_volume)
    with pytest.raises(ValueError, match="缺手续费版本"):
        run_scenario(days, initial_equity=100000, contracts=CONTRACTS)


def test_dated_margin_checks_can_certify_only_supplied_synthetic_scenario():
    days = input_days()
    margins = {d.date: {A: .2, B: .2} for d in days}
    rows = run_scenario(days, initial_equity=100000, contracts=CONTRACTS,
                        risk_margins_by_date=margins)
    assert all(r.post_settlement_risk is not None and not r.post_settlement_risk.breaches for r in rows)
    assert all(r.post_settlement_risk is None for r in
               run_scenario(days, initial_equity=100000, contracts=CONTRACTS))
    del margins[days[1].date]
    with pytest.raises(ValueError, match="缺逐日保证金"):
        run_scenario(days, initial_equity=100000, contracts=CONTRACTS,
                     risk_margins_by_date=margins)


def test_old_contract_pre_settlement_gap_is_fatal():
    days = input_days()
    days[1] = DayInput(days[1].date, days[1].desired,
                       {A: bar(A, days[1].date, 99, 100, 100), B: days[1].bars[B]}, FEES,
                       days[1].execution_volume)
    with pytest.raises(ValueError, match="不连续"):
        run_scenario(days, initial_equity=100000, contracts=CONTRACTS)
