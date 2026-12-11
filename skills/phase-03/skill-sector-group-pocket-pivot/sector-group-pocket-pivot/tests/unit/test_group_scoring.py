from dataclasses import replace

import pytest
from sector_group_pocket_pivot.scoring import (
    GroupScoreContext,
    average_rank_percentile,
    score_group,
)


@pytest.fixture
def group_context() -> GroupScoreContext:
    return GroupScoreContext(
        industry_rates=(0.04, 0.08, 0.12, 0.20),
        sector_rate=0.20,
        market_rate=0.05,
        rate_multiple=4.0,
        fisher_pvalue=0.01,
        median_quality=80.0,
        breadth=0.40,
        price_confirmation_components=(75.0, 80.0, 85.0),
        three_day_coverage=0.80,
    )


def test_isolated_state_has_no_group_score(group_context: GroupScoreContext) -> None:
    assert score_group(replace(group_context, industry_rates=(0.20,), sector_rate=0.20)) is None


def test_group_score_uses_approved_weights(group_context: GroupScoreContext) -> None:
    result = score_group(group_context)
    assert result is not None
    assert result.total == pytest.approx(
        0.30 * result.trigger_rate
        + 0.25 * result.market_excess
        + 0.20 * result.median_quality
        + 0.15 * result.breadth
        + 0.10 * result.price_confirmation
    )


def test_average_rank_percentile_is_fifty_for_one_industry() -> None:
    context = GroupScoreContext(
        industry_rates=(0.20,),
        sector_rate=0.20,
        market_rate=0.05,
        rate_multiple=4.0,
        fisher_pvalue=0.01,
        median_quality=70.0,
        breadth=0.20,
        price_confirmation_components=(50.0, 50.0, 50.0),
        three_day_coverage=0.20,
    )
    assert average_rank_percentile(context.sector_rate, context.industry_rates) == 50.0


def test_group_score_uses_exact_market_breadth_and_price_weights() -> None:
    context = GroupScoreContext(
        industry_rates=(0.01, 0.02),
        sector_rate=0.02,
        market_rate=0.01,
        rate_multiple=4.0,
        fisher_pvalue=0.001,
        median_quality=0.0,
        breadth=0.40,
        three_day_coverage=0.80,
        price_confirmation_components=(10.0, 20.0, 30.0),
    )

    result = score_group(context)

    assert result is not None
    assert result.market_excess == pytest.approx(0.60 * 85.0 + 0.40 * 100.0)
    assert result.breadth == pytest.approx(92.0)
    assert result.price_confirmation == pytest.approx(0.40 * 10.0 + 0.30 * 20.0 + 0.30 * 30.0)


def test_zero_fisher_pvalue_receives_maximum_p_score() -> None:
    context = GroupScoreContext(
        industry_rates=(0.01, 0.02),
        sector_rate=0.02,
        market_rate=0.01,
        rate_multiple=4.0,
        fisher_pvalue=0.0,
        median_quality=0.0,
        breadth=0.30,
        price_confirmation_components=(0.0, 0.0, 0.0),
    )

    result = score_group(context)

    assert result is not None
    assert result.market_excess == pytest.approx(0.60 * 85.0 + 0.40 * 100.0)


@pytest.mark.parametrize(
    ("participation", "expected_current_score"),
    ((0.15, 50.0), (0.30, 100.0), (0.60, 100.0)),
)
def test_breadth_normalizes_current_participation_to_thirty_percent_target(
    participation: float, expected_current_score: float
) -> None:
    context = GroupScoreContext(
        industry_rates=(0.01, 0.02),
        sector_rate=0.02,
        market_rate=0.01,
        rate_multiple=1.0,
        fisher_pvalue=1.0,
        median_quality=0.0,
        breadth=participation,
        three_day_coverage=0.80,
        price_confirmation_components=(0.0, 0.0, 0.0),
    )

    result = score_group(context)

    assert result is not None
    assert result.breadth == pytest.approx(0.60 * expected_current_score + 0.40 * 80.0)
