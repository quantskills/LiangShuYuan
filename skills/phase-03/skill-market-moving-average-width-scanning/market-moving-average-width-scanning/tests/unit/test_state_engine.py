import pandas as pd
import pytest

from market_breadth.models import Settings
from market_breadth.errors import DataContractError
from market_breadth.state_engine.classifier import classify_state
from market_breadth.state_engine.scoring import heat_score


def settings() -> Settings:
    return Settings(
        rule_version="test",
        data_version="test",
        price_mode="qfq",
        ma_windows=(5, 20, 60, 120),
        percentile_window=20,
        change_windows=(5, 20),
        min_listing_days=60,
        coverage_block_below=0.90,
        coverage_warn_below=0.95,
        low_percentile=0.20,
        high_percentile=0.80,
        confirm_days=2,
        arrangement_tolerance=0.01,
        peak_lookback=20,
        peak_min_drop=0.10,
        benchmark_names={},
    )


def _row(date: str, *, coverage: float = 0.99) -> dict[str, object]:
    return {
        "date": date,
        "coverage": coverage,
        "ma20_breadth": 0.10,
        "ma60_breadth": 0.15,
        "ma20_percentile": 0.10,
        "ma60_percentile": 0.15,
        "ma20_change_5d": 0.04,
        "ma20_change_20d": 0.01,
        "ma20_change_5d_percentile": 0.70,
        "ma60_change_5d": 0.02,
        "arrangement": "short_repair_unconfirmed",
        "index_return_20d": -0.02,
        "peak_decay": False,
        "cross_market_divergence": False,
        "cross_confirmation": 0.70,
    }


def two_day_bottom_repair_fixture() -> pd.DataFrame:
    return pd.DataFrame([_row("2026-08-12"), _row("2026-08-13")])


def low_coverage_fixture(coverage: float) -> pd.DataFrame:
    return pd.DataFrame([_row("2026-08-13", coverage=coverage)])


def test_heat_score_uses_locked_weights() -> None:
    score = heat_score(ma20_pct=0.8, ma60_pct=0.6, speed_pct=0.7,
                       arrangement_score=75.0, cross_confirmation=0.6)
    assert score == pytest.approx(70.25)


def test_state_requires_three_evidence_items_and_two_days() -> None:
    got = classify_state(two_day_bottom_repair_fixture(), settings())
    assert got.iloc[0]["candidate_state"] == "bottom_repair"
    assert got.iloc[0]["confirmed_state"] == "state_uncertain"
    assert got.iloc[1]["confirmed_state"] == "bottom_repair"
    assert len(got.iloc[1]["evidence"]) >= 3


def test_blocked_coverage_forces_unknown() -> None:
    got = classify_state(low_coverage_fixture(0.89), settings())
    assert got.iloc[0]["confirmed_state"] == "unknown"
    assert pd.isna(got.iloc[0]["confidence"])


def test_conflicting_rules_are_retained_and_uncertain() -> None:
    row = _row("2026-08-13")
    row.update(
        ma20_percentile=0.85,
        ma60_percentile=0.85,
        index_return_20d=0.03,
        ma20_change_20d=-0.01,
        arrangement="synchronous_expansion",
    )
    got = classify_state(pd.DataFrame([row]), settings())
    assert got.iloc[0]["candidate_state"] == "state_uncertain"
    assert got.iloc[0]["conflicting_rules"] == ["high_divergence", "high_boil", "trend_expansion"]


def test_classification_integrates_heat_score_and_raw_breadth_evidence() -> None:
    got = classify_state(pd.DataFrame([_row("2026-08-13")]), settings())

    assert got.iloc[0]["heat_score"] == pytest.approx(37.5)
    evidence = {item["metric"]: item for item in got.iloc[0]["evidence"]}
    assert evidence["ma20_breadth"]["value"] == pytest.approx(0.10)
    assert evidence["ma60_breadth"]["value"] == pytest.approx(0.15)
    assert {"metric", "value", "threshold", "direction", "source_date", "supporting"} <= set(
        evidence["ma20_breadth"]
    )


def test_warning_rows_keep_state_and_receive_confidence_penalty() -> None:
    passed = classify_state(pd.DataFrame([_row("2026-08-13", coverage=0.99)]), settings())
    warning = classify_state(pd.DataFrame([_row("2026-08-13", coverage=0.92)]), settings())

    assert warning.iloc[0]["coverage_quality"] == "warning"
    assert warning.iloc[0]["candidate_state"] == "bottom_repair"
    assert pd.notna(warning.iloc[0]["confidence"])
    assert warning.iloc[0]["confidence"] < passed.iloc[0]["confidence"]


def test_blocked_coverage_resets_confirmation_run() -> None:
    rows = [_row("2026-08-12"), _row("2026-08-13", coverage=0.89), _row("2026-08-14")]
    got = classify_state(pd.DataFrame(rows), settings())

    assert got["confirmed_state"].tolist() == ["state_uncertain", "unknown", "state_uncertain"]


def test_dates_are_sorted_and_duplicate_keys_are_rejected() -> None:
    shuffled = classify_state(
        pd.DataFrame([_row("2026-08-13"), _row("2026-08-12")]), settings()
    )
    assert shuffled["date"].tolist() == ["2026-08-12", "2026-08-13"]
    assert shuffled.iloc[1]["confirmed_state"] == "bottom_repair"

    with pytest.raises(DataContractError, match="duplicate state keys"):
        classify_state(pd.DataFrame([_row("2026-08-13"), _row("2026-08-13")]), settings())

    with pytest.raises(DataContractError, match="valid dates"):
        classify_state(pd.DataFrame([_row("not-a-date")]), settings())


def test_classification_is_invariant_to_appending_future_rows() -> None:
    prefix = classify_state(pd.DataFrame([_row("2026-08-12"), _row("2026-08-13")]), settings())
    appended = classify_state(
        pd.DataFrame([_row("2026-08-12"), _row("2026-08-13"), _row("2026-08-14")]), settings()
    )

    assert prefix.iloc[:2].reset_index(drop=True).to_dict("records") == appended.iloc[:2].reset_index(drop=True).to_dict("records")


def test_confirmation_is_independent_for_interleaved_universes() -> None:
    rows = [
        {**_row("2026-08-12"), "universe": "all_a"},
        {**_row("2026-08-12"), "universe": "hs300"},
        {**_row("2026-08-13"), "universe": "all_a"},
        {**_row("2026-08-13"), "universe": "hs300"},
    ]

    got = classify_state(pd.DataFrame(rows), settings())

    assert got["confirmed_state"].tolist() == ["state_uncertain", "state_uncertain", "bottom_repair", "bottom_repair"]


def test_confirmation_is_independent_for_rule_and_data_versions() -> None:
    rows = [
        {**_row("2026-08-12"), "universe": "all_a", "rule_version": "v1", "data_version": "d1"},
        {**_row("2026-08-12"), "universe": "all_a", "rule_version": "v2", "data_version": "d2"},
        {**_row("2026-08-13"), "universe": "all_a", "rule_version": "v1", "data_version": "d1"},
        {**_row("2026-08-13"), "universe": "all_a", "rule_version": "v2", "data_version": "d2"},
    ]

    got = classify_state(pd.DataFrame(rows), settings())

    assert got["confirmed_state"].tolist() == ["state_uncertain", "state_uncertain", "bottom_repair", "bottom_repair"]


def test_classifier_rejects_non_finite_numeric_inputs() -> None:
    for column in ("coverage", "ma20_percentile", "cross_confirmation"):
        row = _row("2026-08-13")
        row[column] = float("nan")
        with pytest.raises(DataContractError, match="finite numeric"):
            classify_state(pd.DataFrame([row]), settings())

    row = _row("2026-08-13")
    row["speed_percentile"] = float("inf")
    with pytest.raises(DataContractError, match="finite numeric"):
        classify_state(pd.DataFrame([row]), settings())

    for value in (float("nan"), float("inf"), float("-inf")):
        row = _row("2026-08-13")
        row["ma20_breadth"] = value
        with pytest.raises(DataContractError, match="finite numeric"):
            classify_state(pd.DataFrame([row]), settings())


def test_classifier_rejects_non_numeric_strings_in_required_numeric_columns() -> None:
    row = _row("2026-08-13")
    row["coverage"] = "not-a-number"

    with pytest.raises(DataContractError, match="finite numeric.*coverage"):
        classify_state(pd.DataFrame([row]), settings())

    row["coverage"] = "0.99"
    with pytest.raises(DataContractError, match="finite numeric.*coverage"):
        classify_state(pd.DataFrame([row]), settings())


def test_classifier_requires_non_null_boolean_inputs() -> None:
    for column, value in (("peak_decay", "false"), ("cross_market_divergence", None)):
        row = _row("2026-08-13")
        row[column] = value
        with pytest.raises(DataContractError, match="boolean"):
            classify_state(pd.DataFrame([row]), settings())


def test_classifier_requires_valid_non_null_arrangement() -> None:
    for value in (None, "not-an-arrangement"):
        row = _row("2026-08-13")
        row["arrangement"] = value
        with pytest.raises(DataContractError, match="arrangement"):
            classify_state(pd.DataFrame([row]), settings())


def test_classifier_lists_all_missing_required_columns() -> None:
    frame = pd.DataFrame([_row("2026-08-13")]).drop(
        columns=["coverage", "arrangement", "cross_confirmation"]
    )

    with pytest.raises(DataContractError, match="arrangement.*coverage.*cross_confirmation"):
        classify_state(frame, settings())
