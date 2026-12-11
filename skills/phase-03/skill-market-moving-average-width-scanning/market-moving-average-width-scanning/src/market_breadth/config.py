from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigurationError
from .models import Settings, Universe, _ImmutableDict
from .data_adapter.benchmarks import CANONICAL_BENCHMARK_SYMBOLS


_REQUIRED_KEYS = (
    "rule_version",
    "data_version",
    "price_mode",
    "ma_windows",
    "percentile_window",
    "change_windows",
    "min_listing_days",
    "coverage",
    "state",
    "peak",
    "benchmark_names",
    "benchmark_symbols",
)


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric")
    return float(value)


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _windows(value: Any, name: str) -> tuple[int, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list of positive integers")
    windows = tuple(_positive_int(item, name) for item in value)
    if not windows:
        raise ValueError(f"{name} must not be empty")
    if len(set(windows)) != len(windows):
        raise ValueError(f"{name} must contain unique positive integers")
    return windows


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a mapping")
    return value


def load_settings(path: Path) -> Settings:
    try:
        with path.open(encoding="utf-8") as stream:
            data = yaml.safe_load(stream)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ConfigurationError(f"could not load configuration: {path}") from exc

    if not isinstance(data, dict):
        raise ConfigurationError("configuration must be a mapping")

    if "coverage" in data:
        coverage = _section(data, "coverage")
        block_below = _number(coverage.get("block_below"), "block_below")
        warn_below = _number(coverage.get("warn_below"), "warn_below")
        if not 0 < block_below < warn_below <= 1:
            raise ValueError("block_below must satisfy 0 < block_below < warn_below <= 1")

    missing = [key for key in _REQUIRED_KEYS if key not in data]
    if missing:
        raise ConfigurationError(f"missing configuration keys: {', '.join(missing)}")

    if not isinstance(data["rule_version"], str) or not data["rule_version"]:
        raise ValueError("rule_version must be a non-empty string")
    if not isinstance(data["data_version"], str) or not data["data_version"]:
        raise ValueError("data_version must be a non-empty string")
    if data["price_mode"] != "qfq":
        raise ValueError("price_mode must be 'qfq'")

    ma_windows = _windows(data["ma_windows"], "ma_windows")
    change_windows = _windows(data["change_windows"], "change_windows")
    percentile_window = _positive_int(data["percentile_window"], "percentile_window")
    min_listing_days = _positive_int(data["min_listing_days"], "min_listing_days")

    state = _section(data, "state")
    low_percentile = _number(state.get("low_percentile"), "low_percentile")
    high_percentile = _number(state.get("high_percentile"), "high_percentile")
    if not 0 <= low_percentile < high_percentile <= 1:
        raise ValueError("percentiles must satisfy 0 <= low_percentile < high_percentile <= 1")
    confirm_days = _positive_int(state.get("confirm_days"), "confirm_days")
    arrangement_tolerance = _number(
        state.get("arrangement_tolerance"), "arrangement_tolerance"
    )
    if not 0 <= arrangement_tolerance <= 1:
        raise ValueError("arrangement_tolerance must be between 0 and 1")

    peak = _section(data, "peak")
    peak_lookback = _positive_int(peak.get("lookback"), "lookback")
    peak_min_drop = _number(peak.get("min_drop"), "min_drop")
    if not 0 < peak_min_drop <= 1:
        raise ValueError("min_drop must be between 0 and 1")

    benchmark_names = data["benchmark_names"]
    required_benchmark_names = {universe.value for universe in Universe}
    if not isinstance(benchmark_names, dict) or not all(
        isinstance(key, str) and isinstance(value, str) and value
        for key, value in benchmark_names.items()
    ) or set(benchmark_names) != required_benchmark_names:
        raise ValueError("benchmark_names must contain exactly the five Universe keys")

    benchmark_symbols = data["benchmark_symbols"]
    if benchmark_symbols != CANONICAL_BENCHMARK_SYMBOLS:
        raise ValueError("benchmark_symbols must match the canonical five-symbol mapping")

    return Settings(
        rule_version=data["rule_version"],
        data_version=data["data_version"],
        price_mode=data["price_mode"],
        ma_windows=ma_windows,
        percentile_window=percentile_window,
        change_windows=change_windows,
        min_listing_days=min_listing_days,
        coverage_block_below=block_below,
        coverage_warn_below=warn_below,
        low_percentile=low_percentile,
        high_percentile=high_percentile,
        confirm_days=confirm_days,
        arrangement_tolerance=arrangement_tolerance,
        peak_lookback=peak_lookback,
        peak_min_drop=peak_min_drop,
        benchmark_names=_ImmutableDict(benchmark_names),
        source_revision=data.get("source_revision", "source-v1"),
        benchmark_symbols=_ImmutableDict(benchmark_symbols),
    )
