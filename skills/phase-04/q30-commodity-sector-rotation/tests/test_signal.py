"""全部为合成日历和行情，不能冒充 PandaData 历史收益。"""
from datetime import date, timedelta

from src.sector import SectorMembership
from src.signal import DominantRecord, signal_at


def mock_inputs():
    days, current = [], date(2025, 1, 2)
    while len(days) < 62:
        if current.weekday() < 5:
            days.append(current.strftime("%Y%m%d"))
        current += timedelta(days=1)
    members = [SectorMembership(x, "DCE", "合成板块", days[0], "20990101", days[0], "synthetic")
               for x in ("A", "B", "C")]
    mains = [DominantRecord("DCE", x, day, f"{x}2509.DCE", day, "synthetic")
             for x in ("A", "B", "C") for day in days[:61]]
    prices = {(f"{x}2509.DCE", day): 100 * (1 + rate) ** i *
              (1 + (0.0002 if i % 2 else -0.0002))
              for x, rate in (("A", 0.004), ("B", 0.002), ("C", 0.001))
              for i, day in enumerate(days[:61])}
    return days, members, mains, prices


def test_signal_uses_61_settlement_dates_and_executes_only_next_day():
    days, members, mains, prices = mock_inputs()
    result = signal_at(days, 60, members, mains, prices, ["合成板块"])
    assert result.decision_date == days[60] and result.execution_date == days[61]
    assert result.pairs["合成板块"] == (("DCE", "A"), ("DCE", "C"))
    assert len(result.scores) == 3 and all(value is not None for value in result.scores.values())
    # 修改决策后发生的价格，对已封存的 t 日信号无影响。
    prices[("A2509.DCE", days[61])] = 0.01
    assert signal_at(days, 60, members, mains, prices, ["合成板块"]) == result


def test_late_sector_publication_never_backfills_old_decision():
    days, members, mains, prices = mock_inputs()
    members[1] = SectorMembership("B", "DCE", "合成板块", days[0], "20990101", days[61], "synthetic-late")
    result = signal_at(days, 60, members, mains, prices, ["合成板块"])
    assert result.pairs["合成板块"] is None
    assert ("DCE", "B") not in result.scores


def test_missing_or_late_historical_main_contract_disqualifies_entire_board():
    days, members, mains, prices = mock_inputs()
    row = next(r for r in mains if r.underlying_symbol == "B" and r.date == days[20])
    mains[mains.index(row)] = DominantRecord("DCE", "B", days[20], row.symbol, days[21], "synthetic-late")
    result = signal_at(days, 60, members, mains, prices, ["合成板块"])
    assert result.pairs["合成板块"] is None
    assert result.reasons[("DCE", "B")] == "MISSING_60_LAGGED_MAIN_CONTRACTS_OR_PUBLICATION"


def test_missing_real_contract_settlement_refuses_selection():
    days, members, mains, prices = mock_inputs()
    del prices[("C2509.DCE", days[41])]
    result = signal_at(days, 60, members, mains, prices, ["合成板块"])
    assert result.pairs["合成板块"] is None
    assert result.reasons[("DCE", "C")] == "MISSING_60_REAL_CONTRACT_RETURNS_OR_VOLATILITY"
