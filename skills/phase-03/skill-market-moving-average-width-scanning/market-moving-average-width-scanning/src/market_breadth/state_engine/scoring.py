"""Explainable heat scoring for market breadth states."""

ARRANGEMENT_SCORES = {
    "synchronous_expansion": 100.0,
    "short_stronger": 75.0,
    "short_repair_unconfirmed": 65.0,
    "conflict": 50.0,
    "short_weak_long_strong": 40.0,
    "short_weaker": 25.0,
    "synchronous_contraction": 0.0,
}


def heat_score(
    ma20_pct: float,
    ma60_pct: float,
    speed_pct: float,
    arrangement_score: float,
    cross_confirmation: float,
) -> float:
    """Return the locked weighted heat score on a nominal 0-100 scale."""
    return round(
        30 * ma20_pct
        + 25 * ma60_pct
        + 20 * speed_pct
        + 0.15 * arrangement_score
        + 10 * cross_confirmation,
        6,
    )


__all__ = ["ARRANGEMENT_SCORES", "heat_score"]
