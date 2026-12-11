import pandas as pd
import pytest

from market_breadth.indicators.cross_market import compare_markets


INDEXES = ("all_a", "hs300", "zz500", "chinext", "star50")


def cross_market_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.Timestamp("2026-08-13"),
            "universe": INDEXES,
            "return_20d": [0.020, 0.080, 0.039, 0.060, 0.055],
            "ma20_breadth": [0.600, 0.700, 0.783, 0.690, 0.680],
            "ma20_percentile": [0.40, 0.80, 0.70, 0.90, 0.85],
            "repair_speed_5d": [0.010, 0.040, 0.080, 0.100, 0.090],
            "ma20_change_5d": [-0.010, 0.030, 0.020, 0.040, 0.030],
            "ma60_change_5d": [-0.020, 0.020, 0.010, 0.030, 0.020],
            "coverage": [0.80, 0.99, 0.96, 0.91, 0.89],
        }
    )


def test_return_and_breadth_rankings_are_independent() -> None:
    comparison, spreads = compare_markets(cross_market_fixture())
    hs300 = comparison.query("universe == 'hs300'").iloc[0]
    assert hs300["return_rank_20d"] == 1
    assert hs300["breadth_rank_ma20"] == 2
    assert bool(hs300["participation_mismatch"])
    pair = spreads.query("left_index == 'hs300' and right_index == 'zz500'").iloc[0]
    assert pair["return_20d_spread"] == pytest.approx(0.041)
    assert pair["ma20_breadth_spread"] == pytest.approx(-0.083)


def test_legacy_rank_aliases_remain_available_alongside_new_names() -> None:
    comparison, _ = compare_markets(cross_market_fixture())

    assert "ma20_percentile_rank" in comparison
    assert "percentile_rank_ma20" in comparison
    assert comparison["ma20_percentile_rank"].equals(comparison["percentile_rank_ma20"])
    assert "repair_rank_5d" in comparison
    assert "repair_speed_rank_5d" in comparison
    assert comparison["repair_rank_5d"].equals(comparison["repair_speed_rank_5d"])


def test_structure_label_keeps_supporting_evidence() -> None:
    comparison, _ = compare_markets(cross_market_fixture())
    row = comparison.query("universe == 'hs300'").iloc[0]
    assert row["structure_label"] == "large_cap_index_narrow_leadership"
    assert row["structure_rule"] == "large_cap_index_narrow_leadership"
    assert row["structure_evidence"]["return_leader"] == ["hs300"]
    assert row["structure_evidence"]["breadth_leader"] == ["zz500"]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ([0.01] * 5, "broad_synchronous_expansion"),
        ([-0.01] * 5, "synchronous_contraction"),
    ],
)
def test_structure_labels_cover_synchronous_extremes(
    changes: list[float], expected: str
) -> None:
    frame = cross_market_fixture()
    frame["ma20_change_5d"] = changes
    frame["ma60_change_5d"] = changes
    if expected == "synchronous_contraction":
        frame["return_20d"] = [0.01, 0.02, 0.03, 0.04, 0.05]
    comparison, _ = compare_markets(frame)
    assert comparison.iloc[0]["structure_label"] == expected


def test_growth_internal_divergence_is_after_growth_leadership() -> None:
    frame = cross_market_fixture()
    frame["return_20d"] = [0.01] * 5
    frame["return_20d"] = [-0.01, 0.01, 0.02, 0.03, 0.00]
    frame["ma20_breadth"] = [0.40, 0.50, 0.90, 0.40, 0.30]
    frame["repair_speed_5d"] = [0.01, 0.02, 0.03, 0.04, 0.00]
    comparison, _ = compare_markets(frame)
    assert comparison.iloc[0]["structure_label"] == "growth_internal_divergence"


def test_all_supported_windows_emit_ranks_leaders_laggards_and_spreads() -> None:
    frame = cross_market_fixture()
    for window in (5, 20, 60, 120):
        frame[f"ma{window}_breadth"] = [0.60, 0.70, 0.80, 0.50, 0.40]
        frame[f"ma{window}_percentile"] = [0.50, 0.60, 0.70, 0.40, 0.30]
    frame["return_5d"] = [0.01, 0.04, 0.02, 0.03, -0.01]

    comparison, spreads = compare_markets(frame, windows=(5, 20, 60, 120))

    assert "breadth_rank_ma5" in comparison
    assert "breadth_rank_ma120" in comparison
    assert comparison.iloc[0]["leaders"]["breadth_ma5"] == ["zz500"]
    assert comparison.iloc[0]["laggards"]["breadth_ma5"] == ["star50"]
    assert {"breadth_ma5_spread", "breadth_ma120_spread"} <= set(spreads)
    assert {"leader", "laggard"} <= set(spreads["breadth_ma5_spread_type"])


@pytest.mark.parametrize("windows", [(10, 20, 60), (20, 60, 120)])
def test_compare_markets_rejects_unsupported_or_structure_incomplete_windows(
    windows: tuple[int, ...],
) -> None:
    with pytest.raises(ValueError, match="windows"):
        compare_markets(cross_market_fixture(), windows=windows)


def test_coverage_status_uses_explicit_thresholds_and_unknown_when_missing() -> None:
    frame = cross_market_fixture()
    comparison, _ = compare_markets(
        frame, coverage_block_below=0.90, coverage_warn_below=0.95
    )

    assert comparison["coverage_status"].tolist() == [
        "blocked", "warning", "pass", "blocked", "pass"
    ]


@pytest.mark.parametrize("bad_date", [20260813, "2026-08-13T00:00:00+08:00"])
def test_compare_markets_rejects_numeric_and_timezone_aware_dates(bad_date: object) -> None:
    frame = cross_market_fixture().assign(date=bad_date)

    with pytest.raises(ValueError, match="date"):
        compare_markets(frame)


def test_compare_markets_rejects_extra_coverage_columns() -> None:
    frame = cross_market_fixture().assign(ma20_coverage=0.95)

    with pytest.raises(ValueError, match="coverage"):
        compare_markets(frame)


@pytest.mark.parametrize(
    "mutator",
    [
        lambda frame: frame.assign(universe=frame["universe"].replace({"all_a": "other"})),
        lambda frame: frame.assign(date=["not-a-date"] * len(frame)),
        lambda frame: frame.assign(return_20d=frame["return_20d"].where(frame.index != 0)),
        lambda frame: frame.assign(ma20_breadth=frame["ma20_breadth"].astype(str)),
    ],
)
def test_invalid_universe_date_null_or_metric_is_rejected(mutator) -> None:
    with pytest.raises(ValueError):
        compare_markets(mutator(cross_market_fixture()))


def test_shuffled_input_has_deterministic_sorted_outputs() -> None:
    frame = cross_market_fixture()
    expected_comparison, expected_spreads = compare_markets(frame)
    actual_comparison, actual_spreads = compare_markets(frame.sample(frac=1, random_state=7))

    pd.testing.assert_frame_equal(actual_comparison, expected_comparison)
    pd.testing.assert_frame_equal(actual_spreads, expected_spreads)
