"""Security moving averages and point-in-time breadth aggregation."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from market_breadth.errors import DataContractError


def _validate_windows(windows: Sequence[int]) -> tuple[int, ...]:
    normalized = tuple(windows)
    if not normalized or any(
        not isinstance(window, int) or isinstance(window, bool) or window <= 0
        for window in normalized
    ):
        raise ValueError("windows must contain positive integers")
    if len(set(normalized)) != len(normalized):
        raise ValueError("windows must be unique")
    return normalized


def _reject_null_keys(frame: pd.DataFrame, keys: Sequence[str], label: str) -> None:
    if frame[list(keys)].isna().any().any():
        raise DataContractError(f"null {label} keys: {','.join(keys)}")


def _validate_boolean_column(values: pd.Series, label: str) -> None:
    if values.isna().any() or not values.map(
        lambda value: isinstance(value, (bool, np.bool_))
    ).all():
        raise DataContractError(f"{label} must be non-null booleans")


def compute_security_mas(prices: pd.DataFrame, windows: Sequence[int]) -> pd.DataFrame:
    """Compute trailing simple moving averages for each security."""
    required = {"date", "symbol", "close"}
    if not isinstance(prices, pd.DataFrame) or not required.issubset(prices.columns):
        raise DataContractError(f"prices missing required columns: {sorted(required)}")
    windows = _validate_windows(windows)
    out = prices[["date", "symbol", "close"]].copy()
    _reject_null_keys(out, ("date", "symbol"), "price")
    if out.duplicated(["date", "symbol"]).any():
        raise DataContractError("duplicate price keys: date,symbol")
    if out["close"].map(lambda value: isinstance(value, (bool, np.bool_))).any():
        raise DataContractError("close must be numeric")
    try:
        out["close"] = pd.to_numeric(out["close"], errors="raise")
    except (TypeError, ValueError) as exc:
        raise DataContractError("close must be numeric") from exc
    if out["close"].isna().any() or out["close"].le(0).any():
        raise DataContractError("close must be positive")

    out = out.sort_values(["symbol", "date"], kind="mergesort").reset_index(drop=True)
    for window in windows:
        ma_col = f"ma{window}"
        ma = (out.groupby("symbol", sort=False)["close"]
              .rolling(window, min_periods=window).mean()
              .reset_index(level=0, drop=True))
        out[ma_col] = ma.reindex(out.index)
        above_col = f"above_ma{window}"
        out[above_col] = out["close"].gt(out[ma_col]).astype("boolean")
        out.loc[out[ma_col].isna(), above_col] = pd.NA
    return out


def aggregate_breadth(
    membership: pd.DataFrame,
    security_mas: pd.DataFrame,
    windows: Sequence[int],
) -> pd.DataFrame:
    """Aggregate included point-in-time members into breadth facts."""
    required_membership = {"date", "universe", "symbol", "included"}
    if not isinstance(membership, pd.DataFrame) or not required_membership.issubset(
        membership.columns
    ):
        raise DataContractError(
            f"membership missing required columns: {sorted(required_membership)}"
        )
    if not isinstance(security_mas, pd.DataFrame) or not {"date", "symbol"}.issubset(
        security_mas.columns
    ):
        raise DataContractError("security_mas missing required columns: ['date', 'symbol']")
    windows = _validate_windows(windows)
    _reject_null_keys(membership, ("date", "universe", "symbol"), "membership")
    _validate_boolean_column(membership["included"], "included")
    _reject_null_keys(security_mas, ("date", "symbol"), "security MA")
    included = membership.loc[membership["included"].eq(True)].copy()
    if included.duplicated(["date", "universe", "symbol"]).any():
        raise DataContractError("duplicate included membership keys: date,universe,symbol")
    if security_mas.duplicated(["date", "symbol"]).any():
        raise DataContractError("duplicate security MA keys: date,symbol")
    joined = included.merge(
        security_mas,
        on=["date", "symbol"],
        how="left",
        validate="many_to_one",
    )

    # Validate that all required MA columns exist for all windows
    for window in windows:
        ma_col = f"ma{window}"
        above_col = f"above_ma{window}"
        if ma_col not in joined.columns or above_col not in joined.columns:
            raise DataContractError(f"security_mas missing columns for window {window}")

    # Build long table by concatenating each window's slice
    long_rows = []
    for window in windows:
        ma_col = f"ma{window}"
        above_col = f"above_ma{window}"
        window_slice = joined[["date", "universe", ma_col, above_col]].copy()
        window_slice["ma_window"] = window
        window_slice.rename(columns={ma_col: "ma", above_col: "above"}, inplace=True)
        long_rows.append(window_slice)

    long = pd.concat(long_rows, ignore_index=True)

    # Create categorical for ma_window with proper ordering (for internal use only)
    ma_window_cat = pd.Categorical(long["ma_window"], categories=windows, ordered=True)

    # Calculate eligible_count per (date, universe)
    eligible_per_group = joined.groupby(["date", "universe"]).size()
    long = long.merge(
        eligible_per_group.reset_index(name="eligible_count"),
        on=["date", "universe"],
        how="left",
    )

    # Vectorized calculations
    long["calculable"] = long["ma"].notna()

    # ``above`` is a pandas nullable ``boolean`` column.  Combining a nullable
    # BooleanArray with a plain-bool Series via ``&`` hits a pandas kernel bug
    # (observed on 2.3.x) that silently returns all-False on large frames — the
    # per-day universe is small enough in tests to mask it but the full ~8M-row
    # long table triggers it, zeroing every ``above_ma_count``.  Materialize the
    # mask as a NumPy plain-bool array first (NA -> False, i.e. not-above) so the
    # ``&`` and the groupby-sum operate on stable dtypes.
    above_true = long["above"].to_numpy(dtype=bool, na_value=False)
    long["above_hit"] = above_true & long["calculable"].to_numpy()

    # Group aggregations using categorical for proper ordering
    grouped = long.groupby([long["date"], long["universe"], ma_window_cat], sort=False, observed=True)
    calculable_count = grouped["calculable"].sum().astype("int64")
    above_ma_count = grouped["above_hit"].sum().astype("int64")

    # Build result with proper dtype handling
    result = (
        long[["date", "universe", "ma_window", "eligible_count"]]
        .drop_duplicates()
        .reset_index(drop=True)
    )
    # Convert ma_window back to int64
    result["ma_window"] = result["ma_window"].astype("int64")

    result["calculable_count"] = result.apply(
        lambda row: int(
            calculable_count.get((row["date"], row["universe"], row["ma_window"]), 0)
        ),
        axis=1,
    )
    result["above_ma_count"] = result.apply(
        lambda row: int(above_ma_count.get((row["date"], row["universe"], row["ma_window"]), 0)),
        axis=1,
    )

    # Calculate coverage (always float64)
    result["coverage"] = result["calculable_count"] / result["eligible_count"]

    # Determine if any row has no calculable members
    has_no_calculable = (result["calculable_count"] == 0).any()

    # Build breadth and quality_flag with dtype handling
    if has_no_calculable:
        # Use object dtype for breadth and pd.NA for missing values
        result["breadth"] = result.apply(
            lambda row: (
                row["above_ma_count"] / row["calculable_count"]
                if row["calculable_count"] > 0
                else pd.NA
            ),
            axis=1,
        )
        result["breadth"] = result["breadth"].astype("object")
    else:
        # All calculable, use pure float64
        result["breadth"] = result.apply(
            lambda row: (
                row["above_ma_count"] / row["calculable_count"]
                if row["calculable_count"] > 0
                else np.nan
            ),
            axis=1,
        )

    result["quality_flag"] = result["calculable_count"].apply(
        lambda count: None if count > 0 else "no_calculable_members"
    )
    result["quality_flag"] = result["quality_flag"].astype("object")

    # Reorder columns
    columns = [
        "date", "universe", "ma_window", "eligible_count", "calculable_count",
        "above_ma_count", "breadth", "coverage", "quality_flag",
    ]
    result = result[columns]

    if not result.empty:
        if not (result["above_ma_count"] <= result["calculable_count"]).all():
            raise DataContractError("breadth invariant violated: above_ma_count")
        if not (result["calculable_count"] <= result["eligible_count"]).all():
            raise DataContractError("breadth invariant violated: calculable_count")
        if not result["breadth"].dropna().between(0, 1).all():
            raise DataContractError("breadth invariant violated: breadth")
        if not result["coverage"].between(0, 1).all():
            raise DataContractError("breadth invariant violated: coverage")
    return result


__all__ = ["aggregate_breadth", "compute_security_mas"]
