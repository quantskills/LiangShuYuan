from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Any, cast

import yaml  # type: ignore[import-untyped]

from .errors import ConfigurationError
from .models import FailureReason, SectorState

Node = tuple[float, float]


@dataclass(frozen=True)
class BaseRules:
    windows: tuple[int, ...]
    min_coverage: float
    min_contraction_conditions: int
    max_range: float
    max_atr_ratio: float
    max_volatility_ratio: float
    max_intraday_range_ratio: float
    latest_range_ratio: float
    min_normalized_slope: float
    max_six_day_return: float
    max_three_day_return: float


@dataclass(frozen=True)
class PivotRules:
    min_close_location: float
    min_return: float
    atr_return_multiplier: float
    min_volume_ratio: float
    min_signal_amount: float
    min_prior_amount: float
    min_ma10_extension: float
    max_ma10_extension: float
    max_ma20_extension: float
    max_prior_base_extension: float


@dataclass(frozen=True)
class GroupRules:
    min_members: int
    min_coverage: float
    min_signals: int
    min_signal_rate: float
    min_market_multiple: float
    min_fisher_pvalue: float
    min_median_quality: float
    min_three_day_members: int
    min_three_day_coverage: float
    min_three_day_quality_members: int


@dataclass(frozen=True)
class ScoreRules:
    quality_weights: tuple[float, ...]
    group_weights: tuple[float, ...]
    volume_nodes: tuple[Node, ...]
    prior_volume_nodes: tuple[Node, ...]
    close_location_nodes: tuple[Node, ...]
    body_gain_nodes: tuple[Node, ...]
    upper_shadow_nodes: tuple[Node, ...]
    contraction_nodes: tuple[Node, ...]
    latest_range_nodes: tuple[Node, ...]
    position_nodes: tuple[Node, ...]
    rate_multiple_nodes: tuple[Node, ...]
    amount_change_nodes: tuple[Node, ...]
    display_decimals: int


@dataclass(frozen=True)
class RuleConfig:
    rule_version: str
    data_version: str
    base: BaseRules
    pivot: PivotRules
    group: GroupRules
    score: ScoreRules
    price_abs_tolerance: float
    price_rel_tolerance: float
    adjustment_factor_tolerance: float
    failure_priority: tuple[FailureReason, ...]
    state_priority: tuple[SectorState, ...]


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ConfigurationError(f"{name} must be a mapping")
    return cast(Mapping[str, Any], value)


def _get(mapping: Mapping[str, Any], key: str, parent: str) -> Any:
    if key not in mapping:
        raise ConfigurationError(f"missing {parent}.{key}")
    return mapping[key]


def _float(mapping: Mapping[str, Any], key: str, parent: str) -> float:
    value = _get(mapping, key, parent)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigurationError(f"{parent}.{key} must be numeric")
    return float(value)


def _integer(mapping: Mapping[str, Any], key: str, parent: str, *, minimum: int = 0) -> int:
    value = _get(mapping, key, parent)
    if type(value) is not int or value < minimum:
        raise ConfigurationError(f"{parent}.{key} must be an integer >= {minimum}")
    return value


def _fraction(value: float, name: str) -> float:
    if not 0.0 <= value <= 1.0:
        raise ConfigurationError(f"{name} must be in [0, 1]")
    return value


def _nodes(mapping: Mapping[str, Any], key: str) -> tuple[Node, ...]:
    raw = _get(mapping, key, "score")
    if not isinstance(raw, list) or not raw:
        raise ConfigurationError(f"score.{key} must contain interpolation nodes")
    nodes_list: list[Node] = []
    for pair in raw:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ConfigurationError(f"score.{key} nodes must be numeric pairs")
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in pair):
            raise ConfigurationError(f"score.{key} nodes must be numeric pairs")
        x, y = float(pair[0]), float(pair[1])
        if not isfinite(x) or not isfinite(y) or not 0.0 <= y <= 100.0:
            raise ConfigurationError(f"score.{key} nodes contain values outside the contract")
        nodes_list.append((x, y))
    nodes = tuple(nodes_list)
    if any(nodes[index][0] >= nodes[index + 1][0] for index in range(len(nodes) - 1)):
        raise ConfigurationError(f"score.{key} x values must increase")
    return nodes


def _weights(mapping: Mapping[str, Any], key: str) -> tuple[float, ...]:
    raw = _get(mapping, key, "score")
    if not isinstance(raw, list) or not raw:
        raise ConfigurationError(f"score.{key} must be a list")
    try:
        values = tuple(
            _fraction(_float_value(value, f"score.{key}"), f"score.{key}") for value in raw
        )
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(f"score.{key} must contain numeric weights") from exc
    if abs(sum(values) - 1.0) > 1e-9:
        raise ConfigurationError(f"score.{key} must sum to one")
    return values


def _float_value(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigurationError(f"{name} must be numeric")
    return float(value)


def load_config(path: Path) -> RuleConfig:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigurationError(f"could not load {path}") from exc
    root = _mapping(raw, "root")
    base_raw = _mapping(_get(root, "base", "root"), "base")
    pivot_raw = _mapping(_get(root, "pivot", "root"), "pivot")
    group_raw = _mapping(_get(root, "group", "root"), "group")
    score_raw = _mapping(_get(root, "score", "root"), "score")

    windows_raw = _get(base_raw, "windows", "base")
    if (
        not isinstance(windows_raw, list)
        or not windows_raw
        or any(type(x) is not int or x <= 0 for x in windows_raw)
    ):
        raise ConfigurationError("base.windows must be a list of positive integers")
    windows = tuple(windows_raw)
    if any(windows[i] <= windows[i + 1] for i in range(len(windows) - 1)):
        raise ConfigurationError("base.windows must be strictly decreasing")

    base = BaseRules(
        windows=windows,
        min_coverage=_fraction(_float(base_raw, "min_coverage", "base"), "base.min_coverage"),
        min_contraction_conditions=_integer(
            base_raw, "min_contraction_conditions", "base", minimum=1
        ),
        max_range=_fraction(_float(base_raw, "max_range", "base"), "base.max_range"),
        max_atr_ratio=_float(base_raw, "max_atr_ratio", "base"),
        max_volatility_ratio=_float(base_raw, "max_volatility_ratio", "base"),
        max_intraday_range_ratio=_float(base_raw, "max_intraday_range_ratio", "base"),
        latest_range_ratio=_float(base_raw, "latest_range_ratio", "base"),
        min_normalized_slope=_float(base_raw, "min_normalized_slope", "base"),
        max_six_day_return=_fraction(
            _float(base_raw, "max_six_day_return", "base"), "base.max_six_day_return"
        ),
        max_three_day_return=_fraction(
            _float(base_raw, "max_three_day_return", "base"), "base.max_three_day_return"
        ),
    )
    pivot = PivotRules(
        min_close_location=_fraction(
            _float(pivot_raw, "min_close_location", "pivot"), "pivot.min_close_location"
        ),
        min_return=_fraction(_float(pivot_raw, "min_return", "pivot"), "pivot.min_return"),
        atr_return_multiplier=_float(pivot_raw, "atr_return_multiplier", "pivot"),
        min_volume_ratio=_float(pivot_raw, "min_volume_ratio", "pivot"),
        min_signal_amount=_float(pivot_raw, "min_signal_amount", "pivot"),
        min_prior_amount=_float(pivot_raw, "min_prior_amount", "pivot"),
        min_ma10_extension=_fraction(
            _float(pivot_raw, "min_ma10_extension", "pivot"), "pivot.min_ma10_extension"
        ),
        max_ma10_extension=_fraction(
            _float(pivot_raw, "max_ma10_extension", "pivot"), "pivot.max_ma10_extension"
        ),
        max_ma20_extension=_fraction(
            _float(pivot_raw, "max_ma20_extension", "pivot"), "pivot.max_ma20_extension"
        ),
        max_prior_base_extension=_fraction(
            _float(pivot_raw, "max_prior_base_extension", "pivot"), "pivot.max_prior_base_extension"
        ),
    )
    if any(value <= 0 for value in (pivot.min_signal_amount, pivot.min_prior_amount)):
        raise ConfigurationError("liquidity thresholds must be positive")
    group = GroupRules(
        min_members=_integer(group_raw, "min_members", "group", minimum=1),
        min_coverage=_fraction(_float(group_raw, "min_coverage", "group"), "group.min_coverage"),
        min_signals=_integer(group_raw, "min_signals", "group", minimum=1),
        min_signal_rate=_fraction(
            _float(group_raw, "min_signal_rate", "group"), "group.min_signal_rate"
        ),
        min_market_multiple=_float(group_raw, "min_market_multiple", "group"),
        min_fisher_pvalue=_fraction(
            _float(group_raw, "min_fisher_pvalue", "group"), "group.min_fisher_pvalue"
        ),
        min_median_quality=_float(group_raw, "min_median_quality", "group"),
        min_three_day_members=_integer(group_raw, "min_three_day_members", "group", minimum=1),
        min_three_day_coverage=_fraction(
            _float(group_raw, "min_three_day_coverage", "group"), "group.min_three_day_coverage"
        ),
        min_three_day_quality_members=_integer(
            group_raw, "min_three_day_quality_members", "group", minimum=1
        ),
    )
    score = ScoreRules(
        quality_weights=_weights(score_raw, "quality_weights"),
        group_weights=_weights(score_raw, "group_weights"),
        volume_nodes=_nodes(score_raw, "volume_nodes"),
        prior_volume_nodes=_nodes(score_raw, "prior_volume_nodes"),
        close_location_nodes=_nodes(score_raw, "close_location_nodes"),
        body_gain_nodes=_nodes(score_raw, "body_gain_nodes"),
        upper_shadow_nodes=_nodes(score_raw, "upper_shadow_nodes"),
        contraction_nodes=_nodes(score_raw, "contraction_nodes"),
        latest_range_nodes=_nodes(score_raw, "latest_range_nodes"),
        position_nodes=_nodes(score_raw, "position_nodes"),
        rate_multiple_nodes=_nodes(score_raw, "rate_multiple_nodes"),
        amount_change_nodes=_nodes(score_raw, "amount_change_nodes"),
        display_decimals=_integer(score_raw, "display_decimals", "score"),
    )
    priorities = _mapping(_get(root, "priorities", "root"), "priorities")
    try:
        failure_priority = tuple(
            FailureReason(value) for value in _get(priorities, "failure", "priorities")
        )
        state_priority = tuple(
            SectorState(value) for value in _get(priorities, "state", "priorities")
        )
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("invalid priority value") from exc
    tolerances = _mapping(_get(root, "tolerances", "root"), "tolerances")
    return RuleConfig(
        rule_version=str(_get(root, "rule_version", "root")),
        data_version=str(_get(root, "data_version", "root")),
        base=base,
        pivot=pivot,
        group=group,
        score=score,
        price_abs_tolerance=_float(tolerances, "price_abs", "tolerances"),
        price_rel_tolerance=_float(tolerances, "price_rel", "tolerances"),
        adjustment_factor_tolerance=_float(tolerances, "adjustment_factor", "tolerances"),
        failure_priority=failure_priority,
        state_priority=state_priority,
    )
