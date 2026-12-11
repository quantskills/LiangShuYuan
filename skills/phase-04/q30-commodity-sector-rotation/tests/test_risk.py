"""合成全组合风险测试；费率/保证金在真实运行时必须按日自 PandaData 溯源。"""
import pytest

from src.risk import assess_risk
from src.rotation import Bar, Contract


def mock_book():
    symbols = [f"B{i}{side}.DCE" for i in range(3) for side in ("L", "S")]
    contracts = {s: Contract(s, s, 10, 1, f"板{s[1]}") for s in symbols}
    bars = {s: Bar(s, "20250709", 100, 100, 100, 1000, 2000, 120, 80) for s in symbols}
    return symbols, contracts, bars


def test_per_board_neutrality_does_not_prove_global_net_limit():
    symbols, contracts, bars = mock_book()
    positions = {s: 10 if s[2] == "L" else -6 for s in symbols}
    risk = assess_risk(positions, bars, contracts, {s: .2 for s in symbols}, 100000)
    assert risk.abs_net_ratio == pytest.approx(.12)
    assert all(v == pytest.approx(.04) for v in risk.sector_abs_net_ratios.values())
    assert risk.breaches == ("GLOBAL_NET",)


def test_aggregate_margin_fails_when_each_sector_seems_small():
    symbols, contracts, bars = mock_book()
    positions = {s: 10 if s[2] == "L" else -10 for s in symbols}
    risk = assess_risk(positions, bars, contracts, {s: .7 for s in symbols}, 100000)
    assert risk.gross_ratio == pytest.approx(.6)
    assert risk.margin_ratio == pytest.approx(.42)
    assert risk.breaches == ("GLOBAL_MARGIN",)


def test_per_leg_and_per_sector_caps_are_separate():
    symbols, contracts, bars = mock_book()
    risk = assess_risk({symbols[0]: 30, symbols[1]: -16}, bars, contracts,
                       {s: .1 for s in symbols}, 100000)
    assert "LEG:B0L.DCE" in risk.breaches
    assert "SECTOR_GROSS:板0" in risk.breaches
    assert "SECTOR_NET:板0" in risk.breaches


def test_missing_or_invalid_margin_never_means_free_position():
    symbols, contracts, bars = mock_book()
    with pytest.raises(ValueError, match="缺合约行情/乘数/逐期保证金"):
        assess_risk({symbols[0]: 1}, bars, contracts, {}, 100000)
    with pytest.raises(ValueError, match="参数非法"):
        assess_risk({symbols[0]: 1}, bars, contracts, {symbols[0]: 0}, 100000)
    with pytest.raises(ValueError, match="整数"):
        assess_risk({symbols[0]: 1.5}, bars, contracts, {symbols[0]: .2}, 100000)
