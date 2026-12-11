import math

import pytest
from sector_group_pocket_pivot.statistics import group_statistics


def test_market_rate_excludes_sector_members() -> None:
    stats = group_statistics(sector_signals=3, sector_eligible=10, all_signals=5, all_eligible=100)
    assert stats.market_rate == 2 / 90
    assert stats.sector_rate == 0.3


def test_zero_market_rate_is_json_safe() -> None:
    stats = group_statistics(sector_signals=3, sector_eligible=10, all_signals=3, all_eligible=100)
    assert stats.rate_multiple is None
    assert stats.rate_multiple_infinite is True
    assert stats.group_zscore is None
    assert stats.fisher_pvalue is not None
    assert math.isfinite(stats.fisher_pvalue)


def test_fisher_uses_one_sided_greater_alternative() -> None:
    stats = group_statistics(sector_signals=3, sector_eligible=10, all_signals=5, all_eligible=100)
    assert stats.fisher_pvalue == pytest.approx(0.0066379128971176095)
