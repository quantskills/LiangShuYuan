"""Ex-sector participation statistics used by the sector classifier."""

from dataclasses import dataclass
from math import isfinite, sqrt

from scipy.stats import fisher_exact  # type: ignore[import-untyped]


@dataclass(frozen=True)
class GroupStatistics:
    sector_signals: int
    sector_eligible: int
    outside_signals: int
    outside_eligible: int
    sector_rate: float
    market_rate: float
    fisher_pvalue: float | None
    rate_multiple: float | None
    rate_multiple_infinite: bool
    group_zscore: float | None


def _counts(*, signals: int, eligible: int, name: str) -> None:
    if type(signals) is not int or type(eligible) is not int:
        raise ValueError(f"{name} counts must be integers")
    if eligible < 0 or signals < 0 or signals > eligible:
        raise ValueError(f"invalid {name} counts")


def _finite_or_none(value: float) -> float | None:
    return value if isfinite(value) else None


def group_statistics(
    *, sector_signals: int, sector_eligible: int, all_signals: int, all_eligible: int
) -> GroupStatistics:
    """Calculate rates and one-sided ex-sector significance.

    ``all_signals`` and ``all_eligible`` are the complete market totals. The
    outside-market row is derived by subtracting the sector row, preventing
    sector members from becoming their own benchmark.
    """
    _counts(signals=sector_signals, eligible=sector_eligible, name="sector")
    _counts(signals=all_signals, eligible=all_eligible, name="all-market")
    outside_signals = all_signals - sector_signals
    outside_eligible = all_eligible - sector_eligible
    _counts(signals=outside_signals, eligible=outside_eligible, name="outside")

    sector_rate = sector_signals / sector_eligible if sector_eligible else 0.0
    market_rate = outside_signals / outside_eligible if outside_eligible else 0.0
    table = [
        [sector_signals, sector_eligible - sector_signals],
        [outside_signals, outside_eligible - outside_signals],
    ]
    fisher_pvalue = _finite_or_none(float(fisher_exact(table, alternative="greater").pvalue))

    if market_rate == 0.0:
        rate_multiple = None
        rate_multiple_infinite = True
        group_zscore = None
    else:
        rate_multiple = _finite_or_none(sector_rate / market_rate)
        rate_multiple_infinite = False
        denominator = sqrt(market_rate * (1.0 - market_rate) / sector_eligible)
        group_zscore = (
            _finite_or_none((sector_rate - market_rate) / denominator) if denominator else None
        )

    return GroupStatistics(
        sector_signals=sector_signals,
        sector_eligible=sector_eligible,
        outside_signals=outside_signals,
        outside_eligible=outside_eligible,
        sector_rate=sector_rate,
        market_rate=market_rate,
        fisher_pvalue=fisher_pvalue,
        rate_multiple=rate_multiple,
        rate_multiple_infinite=rate_multiple_infinite,
        group_zscore=group_zscore,
    )
