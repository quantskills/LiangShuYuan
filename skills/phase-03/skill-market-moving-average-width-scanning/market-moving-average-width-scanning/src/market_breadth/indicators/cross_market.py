"""Compare breadth participation and returns across the five market universes."""

from __future__ import annotations

from itertools import combinations
from numbers import Number
from typing import Any, Callable, Sequence

import pandas as pd


UNIVERSES = ("all_a", "hs300", "zz500", "chinext", "star50")
STRUCTURE_RULE_ORDER = (
    "broad_synchronous_expansion",
    "large_cap_index_narrow_leadership",
    "mid_cap_leadership",
    "growth_led_repair",
    "growth_internal_divergence",
    "synchronous_contraction",
    "structural_conflict",
)

_REQUIRED_COLUMNS = {
    "date", "universe", "return_20d", "ma20_breadth", "ma20_percentile",
    "repair_speed_5d", "ma20_change_5d", "ma60_change_5d",
}
_WINDOWS = (5, 20, 60, 120)


def _metric_specs(frame: pd.DataFrame, windows: Sequence[int]) -> list[tuple[str, str, str]]:
    """Return (source column, output rank column, public metric name)."""
    specs: list[tuple[str, str, str]] = []
    for window in windows:
        candidates = (
            (f"return_{window}d", f"return_rank_{window}d", f"return_{window}d"),
            (f"ma{window}_breadth", f"breadth_rank_ma{window}", f"breadth_ma{window}"),
            (f"ma{window}_percentile", f"percentile_rank_ma{window}", f"percentile_ma{window}"),
            (f"repair_speed_{window}d", f"repair_speed_rank_{window}d", f"repair_speed_{window}d"),
        )
        specs.extend(spec for spec in candidates if spec[0] in frame)
        change_prefix = f"ma{window}_change_"
        for column in sorted(c for c in frame if c.startswith(change_prefix)):
            suffix = column[len(change_prefix):]
            specs.append((column, f"ma{window}_change_rank_{suffix}", column))
    # Keep one ranking for each source column, even if a caller repeats a window.
    return list(dict.fromkeys(specs))


def _validate(frame: pd.DataFrame, windows: Sequence[int]) -> tuple[pd.DataFrame, list[tuple[str, str, str]]]:
    if not isinstance(frame, pd.DataFrame):
        raise ValueError("frame must be a pandas DataFrame")
    missing = _REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"frame missing required columns: {sorted(missing)}")
    if not windows or any(isinstance(w, bool) or not isinstance(w, int) or w <= 0 for w in windows):
        raise ValueError("windows must contain positive integers")
    if len(set(windows)) != len(windows):
        raise ValueError("windows must be unique")
    if not set(windows).issubset(_WINDOWS):
        raise ValueError(f"windows must be supported values from {list(_WINDOWS)}")
    if not {5, 20, 60}.issubset(windows):
        raise ValueError("windows must include structure-required values 5, 20, and 60")

    out = frame.copy()
    raw_dates = out["date"]
    if raw_dates.dropna().map(lambda value: isinstance(value, Number)).any():
        raise ValueError("date must not contain numeric values")
    dates = pd.to_datetime(out["date"], format="mixed", errors="coerce")
    if dates.isna().any():
        raise ValueError("date must contain only parseable, non-null dates")
    if isinstance(dates.dtype, pd.DatetimeTZDtype) or dates.map(
        lambda value: getattr(value, "tzinfo", None) is not None
    ).any():
        raise ValueError("date must be timezone-naive")
    out["date"] = dates
    if out["universe"].isna().any() or not out["universe"].map(lambda value: isinstance(value, str)).all():
        raise ValueError("universe must contain non-null strings")
    if not set(out["universe"]).issubset(UNIVERSES):
        raise ValueError(f"universe must use exactly {list(UNIVERSES)}")
    if out.duplicated(["date", "universe"]).any():
        raise ValueError("duplicate market comparison keys: date,universe")
    for date, group in out.groupby("date", sort=False):
        if set(group["universe"]) != set(UNIVERSES):
            raise ValueError(f"date {date.date()} must contain exactly {list(UNIVERSES)}")

    specs = _metric_specs(out, windows)
    metric_columns = {column for column, _, _ in specs} | _REQUIRED_COLUMNS - {"date", "universe"}
    for column in sorted(metric_columns):
        values = out[column]
        if values.isna().any() or not pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values):
            raise ValueError(f"metric {column} must be non-null numeric")
    extra_coverage_columns = [c for c in out if c.endswith("_coverage")]
    if extra_coverage_columns:
        raise ValueError(f"unsupported coverage columns: {sorted(extra_coverage_columns)}")
    coverage_columns = ["coverage"] if "coverage" in out else []
    for column in coverage_columns:
        values = out[column]
        if not pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values):
            raise ValueError(f"coverage {column} must be numeric")
        if not values.dropna().between(0, 1).all():
            raise ValueError(f"coverage {column} must be between 0 and 1")
    return out.sort_values(["date", "universe"], kind="mergesort").reset_index(drop=True), specs


def _rank(group: pd.DataFrame, column: str) -> pd.Series:
    return group[column].rank(method="min", ascending=False).astype("Int64")


def _leaders_laggards(group: pd.DataFrame, specs: list[tuple[str, str, str]]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    leaders: dict[str, list[str]] = {}
    laggards: dict[str, list[str]] = {}
    for column, rank_column, name in specs:
        leaders[name] = sorted(group.loc[group[rank_column].eq(1), "universe"].tolist())
        worst = int(group[rank_column].max())
        laggards[name] = sorted(group.loc[group[rank_column].eq(worst), "universe"].tolist())
    return leaders, laggards


def _pairwise(group: pd.DataFrame, specs: list[tuple[str, str, str]]) -> list[dict[str, object]]:
    indexed = group.set_index("universe")
    rows: list[dict[str, object]] = []
    for left, right in combinations(UNIVERSES, 2):
        row: dict[str, object] = {
            "date": group["date"].iloc[0], "left_index": left, "right_index": right,
        }
        for column, _, name in specs:
            spread = indexed.loc[left, column] - indexed.loc[right, column]
            row[f"{name}_spread"] = spread
            row[f"{name}_spread_type"] = "leader" if spread > 0 else "laggard" if spread < 0 else "tie"
            if name == "return_20d":
                row["return_20d_spread"] = spread
            elif name == "breadth_ma20":
                row["ma20_breadth_spread"] = spread
        rows.append(row)
    return rows


def _evidence(group: pd.DataFrame, specs: list[tuple[str, str, str]]) -> dict[str, object]:
    leaders, laggards = _leaders_laggards(group, specs)
    indexed = group.set_index("universe")
    return {
        "leaders": leaders,
        "laggards": laggards,
        "return_leader": leaders.get("return_20d", []),
        "breadth_leader": leaders.get("breadth_ma20", []),
        "repair_leader": leaders.get("repair_speed_5d", []),
        "ma20_change": indexed["ma20_change_5d"].to_dict(),
        "ma60_change": indexed["ma60_change_5d"].to_dict(),
        "ranks": indexed[[rank for _, rank, _ in specs]].to_dict(orient="index"),
    }


def _structure_predicates() -> tuple[tuple[str, Callable[[pd.DataFrame], bool]], ...]:
    def by_name(group: pd.DataFrame, name: str) -> pd.Series:
        return group.set_index("universe").loc[name]

    predicates: dict[str, Callable[[pd.DataFrame], bool]] = {
        "broad_synchronous_expansion": lambda group: bool((group["ma20_change_5d"] > 0).all() and (group["ma60_change_5d"] > 0).all()),
        "large_cap_index_narrow_leadership": lambda group: bool(by_name(group, "hs300")["return_rank_20d"] == 1 and by_name(group, "hs300")["breadth_rank_ma20"] > 1),
        "mid_cap_leadership": lambda group: bool(by_name(group, "zz500")["breadth_rank_ma20"] == 1 and by_name(group, "zz500")["repair_speed_rank_5d"] == 1),
        "growth_led_repair": lambda group: bool(by_name(group, "chinext")["ma20_change_rank_5d"] < by_name(group, "hs300")["ma20_change_rank_5d"] and by_name(group, "star50")["ma20_change_rank_5d"] < by_name(group, "hs300")["ma20_change_rank_5d"]),
        "growth_internal_divergence": lambda group: bool(abs(by_name(group, "chinext")["breadth_rank_ma20"] - by_name(group, "star50")["breadth_rank_ma20"]) >= 2),
        "synchronous_contraction": lambda group: bool((group["ma20_change_5d"] < 0).all()),
        "structural_conflict": lambda group: True,
    }
    return tuple((name, predicates[name]) for name in STRUCTURE_RULE_ORDER)


def _label_structure(group: pd.DataFrame, specs: list[tuple[str, str, str]]) -> tuple[str, dict[str, object]]:
    evidence = _evidence(group, specs)
    for name, predicate in _structure_predicates():
        if predicate(group):
            return name, evidence
    raise AssertionError("structural conflict predicate must always match")


def _thresholds(coverage_block_below: float | None, coverage_warn_below: float | None, settings: Any) -> tuple[float, float]:
    block = coverage_block_below
    warn = coverage_warn_below
    if settings is not None and block is None:
        block = getattr(settings, "coverage_block_below", block)
    if settings is not None and warn is None:
        warn = getattr(settings, "coverage_warn_below", warn)
    block = 0.90 if block is None else block
    warn = 0.95 if warn is None else warn
    if isinstance(block, bool) or isinstance(warn, bool) or not isinstance(block, (int, float)) or not isinstance(warn, (int, float)) or not 0 < block < warn <= 1:
        raise ValueError("coverage thresholds must satisfy 0 < block < warn <= 1")
    return float(block), float(warn)


def _coverage_status(value: object, block: float, warn: float) -> str:
    if pd.isna(value):
        return "unknown"
    return "blocked" if value < block else "warning" if value < warn else "pass"


def compare_markets(
    frame: pd.DataFrame,
    *,
    windows: Sequence[int] = _WINDOWS,
    coverage_block_below: float | None = None,
    coverage_warn_below: float | None = None,
    settings: Any = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return deterministic per-date rankings and pairwise metric spreads."""
    block, warn = _thresholds(coverage_block_below, coverage_warn_below, settings)
    comparison, specs = _validate(frame, tuple(windows))
    comparison_parts: list[pd.DataFrame] = []
    spread_rows: list[dict[str, object]] = []
    coverage_column = "coverage" if "coverage" in comparison else None
    for _, group in comparison.groupby("date", sort=True):
        current = group.sort_values("universe", kind="mergesort").copy()
        for column, rank_column, _ in specs:
            current[rank_column] = _rank(current, column)
        if "percentile_rank_ma20" in current:
            current["ma20_percentile_rank"] = current["percentile_rank_ma20"]
        if "repair_speed_rank_5d" in current:
            current["repair_rank_5d"] = current["repair_speed_rank_5d"]
        current["participation_mismatch"] = (current["return_rank_20d"] - current["breadth_rank_ma20"]).abs() >= 1
        current["coverage_status"] = current[coverage_column].map(lambda value: _coverage_status(value, block, warn)) if coverage_column else "unknown"
        label, evidence = _label_structure(current, specs)
        current["structure_label"] = label
        current["structure_rule"] = label
        current["structure_evidence"] = [evidence] * len(current)
        current["leaders"] = [evidence["leaders"]] * len(current)
        current["laggards"] = [evidence["laggards"]] * len(current)
        comparison_parts.append(current)
        spread_rows.extend(_pairwise(current, specs))

    comparison = pd.concat(comparison_parts, ignore_index=True).sort_values(["date", "universe"], kind="mergesort").reset_index(drop=True)
    spreads = pd.DataFrame(spread_rows)
    if not spreads.empty:
        spreads = spreads.sort_values(["date", "left_index", "right_index"], kind="mergesort").reset_index(drop=True)
    return comparison, spreads


__all__ = ["STRUCTURE_RULE_ORDER", "UNIVERSES", "compare_markets"]
