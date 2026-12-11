"""合成单测：其通过绝不等于 PandaData 全历史或 QuantStudio 回测通过。"""
import math
import pytest
from src.rotation import (Bar, Contract, Fee, lagged_contract_returns,
                          score_at, settle_day, size_neutral_pair)


def bar(symbol="A2509.DCE", date="20250709", o=100, p=100, prev=99,
        volume=20000):
    return Bar(symbol, date, p, prev, o, volume, 100000, 120, 80)


def contract(symbol="A2509.DCE", mult=10, tick=1):
    return Contract(symbol, symbol.split("2")[0], mult, tick, "测试板块")


def test_no_roll_jump():
    dates = ["20250701", "20250702", "20250703"]
    chosen = {dates[0]: "OLD", dates[1]: "NEW"}
    prices = {("OLD", dates[0]): 100, ("OLD", dates[1]): 101,
              ("NEW", dates[1]): 200, ("NEW", dates[2]): 202}
    assert lagged_contract_returns(dates, chosen, prices)[1:] == pytest.approx([.01, .01])


def test_roll_missing_old_settlement_is_missing_not_zero():
    dates = ["20250701", "20250702"]
    assert lagged_contract_returns(dates, {dates[0]: "OLD"},
                                   {("OLD", dates[0]): 100}) == [None, None]


def test_score_requires_60_observations_and_20_nonzero_vol():
    xs = [None] + [0.01 + (i % 2) * .002 for i in range(60)]
    assert score_at(xs, 59) is None
    assert math.isfinite(score_at(xs, 60))
    assert score_at([.01] * 60, 59) is None


def test_pair_requires_both_lots():
    assert size_neutral_pair(100000, 3, bar(volume=1000),
                             bar("B2509.DCE", volume=0),
                             contract(), contract("B2509.DCE"),
                             margin_long=.2, margin_short=.2,
                             historical_median_long=1000, historical_median_short=0) == (0, 0)


def test_pair_respects_sector_net_and_gross_after_rounding():
    l, s = size_neutral_pair(1_000_000, 3, bar(), bar("B2509.DCE", o=101),
                             contract(), contract("B2509.DCE"),
                             margin_long=.2, margin_short=.2,
                             historical_median_long=20000, historical_median_short=20000)
    assert l > 0 and s < 0
    assert (l * 1000 + abs(s) * 1010) / 1e6 <= 1 / 3 + 1e-12
    assert abs(l * 1000 - abs(s) * 1010) / 1e6 <= .05 + 1e-12


def test_different_units_and_no_slippage_double_count():
    b, c = bar(p=102), contract()
    net, fee, slip = settle_day({c.symbol: 0}, {c.symbol: 2},
                                {c.symbol: b}, {c.symbol: c},
                                {c.symbol: Fee("per_lot", 3, 4)},
                                slippage_ticks=1, execution_volume={c.symbol: 1000})
    assert (net, fee, slip) == (14, 6, 20)  # 2*10*(102-100)-6-20
    assert Fee("notional_rate", .001, .002).charge(2, 100, 10, "open") == 2


def test_add_to_same_side_charges_only_open():
    c, b = contract(), bar(p=102)
    net, fee, slip = settle_day({c.symbol: 1}, {c.symbol: 3},
                                {c.symbol: b}, {c.symbol: c},
                                {c.symbol: Fee("per_lot", 3, 50)},
                                slippage_ticks=0, execution_volume={c.symbol: 1000})
    assert fee == 6 and slip == 0
    assert net == 10 * (100 - 99) + 3 * 10 * (102 - 100) - 6


def test_missing_fee_or_settlement_or_untradeable_fails_closed():
    c, b = contract(), bar(o=120)
    with pytest.raises(ValueError, match="缺手续费"):
        settle_day({}, {c.symbol: 1}, {c.symbol: b}, {c.symbol: c}, {}, slippage_ticks=1)
    with pytest.raises(ValueError, match="停板"):
        settle_day({}, {c.symbol: 1}, {c.symbol: b}, {c.symbol: c},
                   {c.symbol: Fee("per_lot", 1, 1)}, slippage_ticks=1,
                   execution_volume={c.symbol: 1000})
    with pytest.raises(ValueError, match="缺行情"):
        settle_day({c.symbol: 1}, {}, {}, {c.symbol: c}, {}, slippage_ticks=1)
    with pytest.raises(ValueError, match="执行时段成交量"):
        settle_day({}, {c.symbol: 1}, {c.symbol: bar()}, {c.symbol: c},
                   {c.symbol: Fee("per_lot", 1, 1)}, slippage_ticks=1)
    with pytest.raises(ValueError, match="参与率超限"):
        settle_day({}, {c.symbol: 2}, {c.symbol: bar()}, {c.symbol: c},
                   {c.symbol: Fee("per_lot", 1, 1)}, slippage_ticks=1,
                   execution_volume={c.symbol: 20})


def test_closing_requires_verified_old_open_date_and_rejects_intraday_roundtrip():
    c, b = contract(), bar(p=102)
    fee = {c.symbol: Fee("per_lot", 2, 4, 9)}
    kwargs = dict(slippage_ticks=1, execution_volume={c.symbol: 100})
    with pytest.raises(ValueError, match="旧仓开仓日期"):
        settle_day({c.symbol: 2}, {}, {c.symbol: b}, {c.symbol: c}, fee, **kwargs)
    with pytest.raises(ValueError, match="同日旧仓平今"):
        settle_day({c.symbol: 2}, {}, {c.symbol: b}, {c.symbol: c}, fee,
                   opening_lots={c.symbol: {b.date: 2}}, **kwargs)
    net, charged, slipped = settle_day({c.symbol: 2}, {}, {c.symbol: b}, {c.symbol: c}, fee,
                                        opening_lots={c.symbol: {"20250708": 2}}, **kwargs)
    assert charged == 8 and slipped == 20
    assert net == 2 * c.multiplier * (b.day_session_open - b.pre_settlement) - 28


def test_close_today_is_not_guessed_from_close():
    fee = Fee("per_lot", 1, 2)
    with pytest.raises(ValueError, match="缺平今费"):
        fee.charge(1, 100, 10, "close_today")
