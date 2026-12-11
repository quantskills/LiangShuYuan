"""Daily resonance and three-day diffusion state classification."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from statistics import median

from .config import GroupRules
from .models import SectorResult, SectorState
from .statistics import GroupStatistics, group_statistics


@dataclass(frozen=True)
class SectorContext:
    sector_eligible: int
    sector_signals: int
    all_eligible: int
    all_signals: int
    coverage: float
    signal_qualities: tuple[float, ...] = ()
    three_day_sector_sets: tuple[Iterable[str], Iterable[str], Iterable[str]] = ((), (), ())
    three_day_outside_sets: tuple[Iterable[str], Iterable[str], Iterable[str]] = ((), (), ())
    current_sector_members: set[str] | None = None
    current_outside_members: set[str] | None = None
    three_day_sector_signal_eligible_sets: (
        tuple[Iterable[str], Iterable[str], Iterable[str]] | None
    ) = None
    three_day_outside_signal_eligible_sets: (
        tuple[Iterable[str], Iterable[str], Iterable[str]] | None
    ) = None
    three_day_signal_qualities: Mapping[str, float] = None  # type: ignore[assignment]
    leader_proxy: bool = False
    liquidity_leader_proxy: bool | None = None
    industry_code: str = ""
    industry_name: str = ""
    analysis_date: str = ""

    def __post_init__(self) -> None:
        if self.three_day_signal_qualities is None:
            object.__setattr__(self, "three_day_signal_qualities", {})
        if self.liquidity_leader_proxy is not None:
            object.__setattr__(self, "leader_proxy", self.liquidity_leader_proxy)
        for name, signals, eligible in (
            ("sector", self.three_day_sector_sets, self.three_day_sector_signal_eligible_sets),
            ("outside", self.three_day_outside_sets, self.three_day_outside_signal_eligible_sets),
        ):
            if eligible is None:
                if any(signals):
                    raise ValueError(f"three-day {name} signal eligibility is required")
            elif len(eligible) != 3:
                raise ValueError(f"three-day {name} signal eligibility must contain three sets")


def _median(values: Iterable[float]) -> float | None:
    values = tuple(values)
    return float(median(values)) if values else None


def _three_day_sets(
    context: SectorContext,
) -> tuple[set[str], set[str], set[str], set[str], set[str], set[str]]:
    s1, s2, s3 = (set(day) for day in context.three_day_sector_sets)
    o1, o2, o3 = (set(day) for day in context.three_day_outside_sets)
    if context.three_day_sector_signal_eligible_sets is not None:
        e1, e2, e3 = (set(day) for day in context.three_day_sector_signal_eligible_sets)
        s1 &= e1
        s2 &= e2
        s3 &= e3
    if context.three_day_outside_signal_eligible_sets is not None:
        e1, e2, e3 = (set(day) for day in context.three_day_outside_signal_eligible_sets)
        o1 &= e1
        o2 &= e2
        o3 &= e3
    if context.current_sector_members is not None:
        s1 &= context.current_sector_members
        s2 &= context.current_sector_members
        s3 &= context.current_sector_members
    if context.current_outside_members is not None:
        o1 &= context.current_outside_members
        o2 &= context.current_outside_members
        o3 &= context.current_outside_members
    return s1, s2, s3, o1, o2, o3


def _daily_resonance(
    stats: GroupStatistics,
    context: SectorContext,
    quality: float | None,
    rules: GroupRules,
) -> bool:
    return (
        stats.sector_eligible >= rules.min_members
        and context.coverage >= rules.min_coverage
        and stats.sector_signals >= rules.min_signals
        and stats.sector_rate >= rules.min_signal_rate
        and (
            stats.rate_multiple_infinite
            or (
                stats.rate_multiple is not None
                and stats.rate_multiple >= rules.min_market_multiple
            )
        )
        and stats.fisher_pvalue is not None
        and stats.fisher_pvalue < rules.min_fisher_pvalue
        and quality is not None
        and quality >= rules.min_median_quality
    )


def _diffusion(
    context: SectorContext,
    rules: GroupRules,
) -> tuple[bool, GroupStatistics, tuple[int, int, int], int, int]:
    s1, s2, s3, o1, o2, o3 = _three_day_sets(context)
    sector_unique = s1 | s2 | s3
    outside_unique = o1 | o2 | o3
    new_counts = (len(s1), len(s2 - s1), len(s3 - s1 - s2))
    sector_eligible = (
        len(context.current_sector_members)
        if context.current_sector_members is not None
        else context.sector_eligible
    )
    outside_eligible = (
        len(context.current_outside_members)
        if context.current_outside_members is not None
        else (context.all_eligible - context.sector_eligible)
    )
    stats = group_statistics(
        sector_signals=len(sector_unique),
        sector_eligible=sector_eligible,
        all_signals=len(sector_unique) + len(outside_unique),
        all_eligible=sector_eligible + outside_eligible,
    )
    quality_members = sum(
        value >= rules.min_median_quality
        for symbol, value in context.three_day_signal_qualities.items()
        if symbol in sector_unique
    )
    if not context.three_day_signal_qualities:
        quality_members = sum(
            value >= rules.min_median_quality for value in context.signal_qualities
        )
    passes = (
        len(sector_unique) >= rules.min_three_day_members
        and len(sector_unique) / sector_eligible >= rules.min_three_day_coverage
        if sector_eligible
        else False
    )
    passes = passes and not (new_counts[1] < new_counts[0] and new_counts[2] < new_counts[1])
    passes = passes and (
        stats.rate_multiple_infinite
        or (
            stats.rate_multiple is not None
            and stats.rate_multiple >= rules.min_market_multiple
        )
    )
    passes = (
        passes
        and stats.fisher_pvalue is not None
        and stats.fisher_pvalue < rules.min_fisher_pvalue
    )
    passes = passes and quality_members >= rules.min_three_day_quality_members
    return passes, stats, new_counts, len(sector_unique), len(outside_unique)


def classify_sector(context: SectorContext, *, rules: GroupRules) -> SectorResult:
    """Apply the approved state priority and return explainable diagnostics."""
    stats = group_statistics(
        sector_signals=context.sector_signals,
        sector_eligible=context.sector_eligible,
        all_signals=context.all_signals,
        all_eligible=context.all_eligible,
    )
    quality = _median(context.signal_qualities)
    diffusion, _three_stats, new_counts, sector_unique, outside_unique = _diffusion(context, rules)
    insufficient = (
        context.sector_eligible < rules.min_members or context.coverage < rules.min_coverage
    )
    daily = _daily_resonance(stats, context, quality, rules)
    has_signal = stats.sector_signals > 0 or sector_unique > 0
    leader = (
        1 <= stats.sector_signals <= 2
        and quality is not None
        and quality >= 80.0
        and context.leader_proxy
    )

    if insufficient:
        state = SectorState.INSUFFICIENT_DATA
    elif daily:
        state = SectorState.DAILY_GROUP_RESONANCE
    elif diffusion:
        state = SectorState.THREE_DAY_DIFFUSION
    elif not has_signal:
        state = SectorState.NO_SIGNAL
    elif leader:
        state = SectorState.LEADER_ISOLATED
    elif stats.sector_signals == 1:
        state = SectorState.ISOLATED_PIVOT
    else:
        state = SectorState.GROUP_EMERGENCE

    return SectorResult(
        industry_code=context.industry_code,
        industry_name=context.industry_name,
        analysis_date=context.analysis_date,
        state=state,
        eligible_members=stats.sector_eligible,
        signals=stats.sector_signals,
        coverage=context.coverage,
        sector_rate=stats.sector_rate,
        market_rate=stats.market_rate,
        fisher_pvalue=stats.fisher_pvalue,
        median_quality=quality,
        rate_multiple=stats.rate_multiple,
        rate_multiple_infinite=stats.rate_multiple_infinite,
        group_zscore=stats.group_zscore,
        three_day_sector_unique=sector_unique,
        three_day_outside_unique=outside_unique,
        three_day_coverage=sector_unique / stats.sector_eligible if stats.sector_eligible else None,
        new_1=new_counts[0],
        new_2=new_counts[1],
        new_3=new_counts[2],
        liquidity_leader_proxy=leader,
    )
