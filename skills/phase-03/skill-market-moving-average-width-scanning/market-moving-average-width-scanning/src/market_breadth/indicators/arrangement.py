"""Classify the relationship between breadth moving-average periods."""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd


ARRANGEMENTS = {
    "short_stronger",
    "short_weaker",
    "synchronous_expansion",
    "synchronous_contraction",
    "short_repair_unconfirmed",
    "short_weak_long_strong",
    "conflict",
}


def classify_arrangement(row: Mapping[str, float], tolerance: float) -> str:
    """Classify MA5/20/60/120 breadth levels and their five-day changes."""
    levels = [row[f"ma{window}_breadth"] for window in (5, 20, 60, 120)]
    changes = [row[f"ma{window}_change_5d"] for window in (5, 20, 60, 120)]
    if any(pd.isna(value) for value in levels + changes):
        return "conflict"
    if all(value > tolerance for value in changes):
        return "synchronous_expansion"
    if all(value < -tolerance for value in changes):
        return "synchronous_contraction"
    if levels[0] > levels[1] + tolerance and changes[0] > tolerance:
        return "short_stronger"
    if levels[0] < levels[1] - tolerance and changes[0] < -tolerance:
        return "short_weaker"
    if changes[0] > tolerance and changes[1] <= tolerance:
        return "short_repair_unconfirmed"
    if changes[0] < -tolerance and levels[2] > levels[0] + tolerance:
        return "short_weak_long_strong"
    return "conflict"


__all__ = ["ARRANGEMENTS", "classify_arrangement"]
