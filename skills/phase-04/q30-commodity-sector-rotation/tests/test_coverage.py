"""覆盖测试均为合成历史；结构通过绝不代表真实发布或 QuantStudio 可运行。"""
from datetime import date, timedelta

import pytest

from src.coverage import assess_coverage
from src.sector import SectorMembership
from src.signal import DominantRecord


def universe():
    days = []
    d = date(2025, 1, 2)
    while len(days) < 313:
        if d.weekday() < 5:
            days.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    members, mains, prices = [], [], {}
    for board in range(3):
        for number in range(3):
            symbol = f"B{board}_{number}9999.DCE"
            underlying = f"B{board}_{number}"
            members.append(SectorMembership(underlying, "DCE", f"板{board}",
                                            days[0], "20990101", days[0], "synthetic"))
            for i, day in enumerate(days):
                prices[(symbol, day)] = 100 * (1 + .0004 * (number + 1)) ** i * (1 + .0001 * (-1) ** i)
                mains.append(DominantRecord("DCE", underlying, day, symbol, day, "synthetic"))
    return days, members, mains, prices


def test_313_days_can_cover_252_execution_days_only_structurally():
    days, members, mains, prices = universe()
    result = assess_coverage(days, days[61], members, mains, prices, ["板0", "板1", "板2"])
    assert result["structural_coverage_pass"]
    assert result["oos_execution_days"] == 252
    assert result["eligible_weeks"] == result["scheduled_weeks"] > 40
    assert not result["source_semantics_verified"] and not result["ready_for_formal_backtest"]


def test_late_board_publication_is_never_backfilled():
    days, members, mains, prices = universe()
    late = [SectorMembership(m.underlying_symbol, m.exchange, m.sector,
                             m.effective_from, m.effective_to,
                             days[-1] if m.sector == "板2" else m.available_at, m.source_id)
            for m in members]
    result = assess_coverage(days, days[61], late, mains, prices, ["板0", "板1", "板2"])
    assert not result["structural_coverage_pass"]
    assert result["eligible_weeks"] == 0
    assert all(not day["eligible_boards"]["板2"] for day in result["weekly_matrix"])


def test_one_missing_historical_contract_settlement_poisons_full_lookback():
    days, members, mains, prices = universe()
    del prices[("B2_29999.DCE", days[240])]
    result = assess_coverage(days, days[61], members, mains, prices, ["板0", "板1", "板2"])
    assert not result["structural_coverage_pass"]
    assert any("MISSING_60_REAL_CONTRACT_RETURNS" in str(row["reason_codes"])
               for row in result["weekly_matrix"])


def test_short_oos_and_two_board_request_refused():
    days, members, mains, prices = universe()
    short = assess_coverage(days[:312], days[61], members, mains, prices, ["板0", "板1", "板2"])
    assert not short["structural_coverage_pass"]
    assert "OOS_DAYS: 251 < 252" in short["issues"]
    with pytest.raises(ValueError, match="三个"):
        assess_coverage(days, days[61], members, mains, prices, ["板0", "板1"])
