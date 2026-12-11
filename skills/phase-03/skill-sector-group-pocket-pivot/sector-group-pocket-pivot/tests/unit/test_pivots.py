from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from sector_group_pocket_pivot.config import load_config
from sector_group_pocket_pivot.indicators import add_indicators
from sector_group_pocket_pivot.models import BaseResult, FailureReason, PivotContext, SignalType
from sector_group_pocket_pivot.pivots import detect_pocket_pivot

FIXTURES = Path(__file__).parents[1] / "fixtures"
DEFAULTS = Path(__file__).parents[2] / "config" / "defaults.yml"


def _panel(case: str = "valid") -> pd.DataFrame:
    frame = pd.read_csv(FIXTURES / "pivot_cases.csv", parse_dates=["date"])
    frame = frame.loc[frame["case"] == case].drop(columns="case").copy()
    frame["symbol"] = "000001.SZ"
    frame["raw_high"] = frame["adjusted_high"]
    frame["raw_low"] = frame["adjusted_low"]
    return add_indicators(frame)


@pytest.fixture
def valid_context() -> PivotContext:
    panel = _panel()
    panel.loc[20, "atr20_percent_prior"] = 0.01
    return PivotContext(
        panel=panel,
        analysis_index=20,
        base=BaseResult(
            window=20,
            base_high=101.0,
            base_low=98.5,
            base_range=2.5 / 98.5,
            contraction_conditions=2,
            normalized_slope=0.0,
            valid=True,
        ),
        rules=load_config(DEFAULTS).pivot,
        symbol="000001.SZ",
    )


@pytest.fixture
def invalid_context(valid_context: PivotContext) -> PivotContext:
    panel = valid_context.panel.copy()
    panel.loc[20, "adjusted_close"] = panel.loc[19, "adjusted_close"]
    panel.loc[20, "adjusted_return"] = 0.0
    panel.loc[20, "raw_volume"] = 100_000
    return PivotContext(
        panel=panel,
        analysis_index=20,
        base=valid_context.base,
        rules=valid_context.rules,
        symbol=valid_context.symbol,
    )


def test_volume_compares_with_all_base_down_days(valid_context: PivotContext) -> None:
    result = detect_pocket_pivot(valid_context)
    assert result.is_strict is True
    assert result.volume_to_max_down_volume >= 1.0


def test_analysis_day_is_not_in_max_down_volume(valid_context: PivotContext) -> None:
    valid_context.panel.loc[valid_context.analysis_index, "raw_volume"] = 10_000_000_000
    result = detect_pocket_pivot(valid_context)
    assert result.max_down_volume < 10_000_000_000


def test_primary_failure_uses_contract_priority(invalid_context: PivotContext) -> None:
    result = detect_pocket_pivot(invalid_context)
    assert result.primary_failure_reason is FailureReason.WEAK_PRICE_ACTION
    assert FailureReason.LOW_VOLUME_RATIO in result.all_failure_reasons


def test_first_break_above_base_is_breakout(valid_context: PivotContext) -> None:
    result = detect_pocket_pivot(valid_context)
    assert result.signal_type is SignalType.BREAKOUT


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        (
            lambda frame: frame.__setitem__(
                "raw_volume", frame["raw_volume"].where(frame.index != 20, 99_999)
            ),
            FailureReason.VOLUME_NOT_EXCEED_DOWN_DAY,
        ),
        (
            lambda frame: frame.__setitem__(
                "raw_amount", frame["raw_amount"].where(frame.index != 20, 1)
            ),
            FailureReason.LOW_LIQUIDITY,
        ),
        (
            lambda frame: (
                frame.__setitem__(
                    "raw_high",
                    frame["raw_high"].where(frame.index != 20, frame.loc[20, "adjusted_close"]),
                ),
                frame.__setitem__(
                    "raw_low",
                    frame["raw_low"].where(frame.index != 20, frame.loc[20, "adjusted_close"]),
                ),
            ),
            FailureReason.ONE_PRICE_LIMIT,
        ),
    ],
)
def test_hard_gate_failures_are_reported(
    valid_context: PivotContext, mutation, reason: FailureReason
) -> None:
    mutation(valid_context.panel)
    result = detect_pocket_pivot(valid_context)
    assert reason in result.all_failure_reasons
    assert result.is_strict is False
    assert result.signal_type is None


def test_no_down_day_is_rejected(valid_context: PivotContext) -> None:
    valid_context.panel.loc[:19, "adjusted_close"] = 100.0
    result = detect_pocket_pivot(valid_context)
    assert result.primary_failure_reason is FailureReason.INSUFFICIENT_DOWN_DAYS


def test_missing_down_day_volume_is_rejected(valid_context: PivotContext) -> None:
    valid_context.panel.loc[2, "raw_volume"] = float("nan")
    result = detect_pocket_pivot(valid_context)
    assert result.primary_failure_reason is FailureReason.INSUFFICIENT_DOWN_DAYS


def test_position_extension_is_a_hard_gate(valid_context: PivotContext) -> None:
    valid_context.panel.loc[20, "ma10"] = 90.0
    result = detect_pocket_pivot(valid_context)
    assert result.primary_failure_reason is FailureReason.OVER_EXTENDED
    assert result.is_strict is False


@pytest.mark.parametrize(
    "field",
    [
        "min_ma10_extension",
        "max_ma10_extension",
        "max_ma20_extension",
        "max_prior_base_extension",
    ],
)
def test_position_gate_accepts_exact_configured_boundary(
    valid_context: PivotContext, field: str
) -> None:
    row = valid_context.panel.loc[20]
    extensions = {
        "min_ma10_extension": row["adjusted_close"] / row["ma10"] - 1.0,
        "max_ma10_extension": row["adjusted_close"] / row["ma10"] - 1.0,
        "max_ma20_extension": row["adjusted_close"] / row["ma20"] - 1.0,
        "max_prior_base_extension": row["adjusted_close"] / row["ma20"] - 1.0,
    }
    if field == "max_prior_base_extension":
        extensions[field] = (
            valid_context.panel.loc[19, "adjusted_close"] / valid_context.base.base_high - 1.0
        )
    context = replace(
        valid_context, rules=replace(valid_context.rules, **{field: extensions[field]})
    )

    result = detect_pocket_pivot(context)

    assert FailureReason.OVER_EXTENDED not in result.all_failure_reasons


def test_min_ma10_extension_below_boundary_is_rejected(valid_context: PivotContext) -> None:
    row = valid_context.panel.loc[20]
    extension = row["adjusted_close"] / row["ma10"] - 1.0
    context = replace(
        valid_context,
        rules=replace(valid_context.rules, min_ma10_extension=extension + 1e-9),
    )

    result = detect_pocket_pivot(context)

    assert result.primary_failure_reason is FailureReason.OVER_EXTENDED


def test_missing_required_columns_return_insufficient_data(valid_context: PivotContext) -> None:
    context = replace(valid_context, panel=valid_context.panel.drop(columns="adjusted_close"))

    result = detect_pocket_pivot(context)

    assert result.primary_failure_reason is FailureReason.INSUFFICIENT_DATA
    assert result.all_failure_reasons == (FailureReason.INSUFFICIENT_DATA,)
    assert result.signal_type is None


def test_partial_failure_priority_override_preserves_unlisted_failures(
    invalid_context: PivotContext,
) -> None:
    context = replace(
        invalid_context,
        failure_priority=(FailureReason.LOW_VOLUME_RATIO,),
    )

    result = detect_pocket_pivot(context)

    assert result.primary_failure_reason is FailureReason.LOW_VOLUME_RATIO
    assert FailureReason.WEAK_PRICE_ACTION in result.all_failure_reasons


def test_ma_reclaim_is_typed_before_in_base(valid_context: PivotContext) -> None:
    valid_context.panel.loc[20, "adjusted_close"] = 100.5
    valid_context.panel.loc[20, "adjusted_return"] = 0.03
    valid_context.panel.loc[20, "adjusted_high"] = 101.0
    valid_context.panel.loc[20, "adjusted_low"] = 99.5
    valid_context.panel.loc[20, "ma10"] = 100.0
    valid_context.panel.loc[20, "ma20"] = 101.0
    valid_context.panel.loc[19, "ma10"] = 101.0
    valid_context.panel.loc[19, "ma20"] = 101.0
    result = detect_pocket_pivot(valid_context)
    assert result.signal_type is SignalType.MA_RECLAIM


def test_in_base_is_typed_when_price_does_not_break_base(valid_context: PivotContext) -> None:
    valid_context.panel.loc[20, "adjusted_close"] = 100.5
    valid_context.panel.loc[20, "adjusted_return"] = 0.03
    valid_context.panel.loc[20, "adjusted_high"] = 101.0
    valid_context.panel.loc[20, "adjusted_low"] = 99.5
    valid_context.panel.loc[20, "ma10"] = 99.0
    valid_context.panel.loc[20, "ma20"] = 99.0
    valid_context.panel.loc[19, "ma10"] = 99.0
    valid_context.panel.loc[19, "ma20"] = 99.0
    result = detect_pocket_pivot(valid_context)
    assert result.signal_type is SignalType.IN_BASE


def test_trend_continuation_is_typed_after_other_signal_types(valid_context: PivotContext) -> None:
    valid_context.panel.loc[20, "adjusted_close"] = 103.0
    valid_context.panel.loc[20, "adjusted_return"] = 0.03
    valid_context.panel.loc[20, "ma10"] = 99.0
    valid_context.panel.loc[20, "ma20"] = 99.0
    valid_context.panel.loc[19, "ma10"] = 99.0
    valid_context.panel.loc[19, "ma20"] = 99.0
    trend_context = replace(
        valid_context,
        base=BaseResult(
            window=20,
            base_high=99.0,
            base_low=98.0,
            base_range=1 / 98,
            contraction_conditions=2,
            normalized_slope=0.0,
            valid=True,
        ),
    )
    result = detect_pocket_pivot(trend_context)
    assert result.signal_type is SignalType.TREND_CONTINUATION
