from dataclasses import FrozenInstanceError, fields

import pytest
from sector_group_pocket_pivot.models import (
    BaseResult,
    FailureReason,
    PivotResult,
    QualityComponents,
    SectorResult,
    SectorState,
    SignalType,
)


def test_public_enums_are_stable() -> None:
    assert SignalType.BREAKOUT.value == "BREAKOUT"
    assert FailureReason.NO_VALID_BASE.value == "NO_VALID_BASE"
    assert SectorState.DAILY_GROUP_RESONANCE.value == "DAILY_GROUP_RESONANCE"


def test_public_result_types_are_frozen_dataclasses() -> None:
    assert all(
        cls.__dataclass_params__.frozen
        for cls in (
            BaseResult,
            PivotResult,
            SectorResult,
            QualityComponents,
        )
    )
    assert {field.name for field in fields(QualityComponents)} == {
        "volume_strength",
        "close_quality",
        "base_contraction",
        "position_quality",
        "liquidity_quality",
        "total",
        "grade",
    }


def test_result_instances_cannot_be_mutated() -> None:
    result = BaseResult(
        window=20,
        base_high=10.0,
        base_low=9.0,
        base_range=1 / 9,
        contraction_conditions=2,
        normalized_slope=0.0,
    )
    with pytest.raises(FrozenInstanceError):
        result.window = 30  # type: ignore[misc]
