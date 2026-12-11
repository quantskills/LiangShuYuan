from __future__ import annotations

import json

import pandas as pd
import pytest

from market_breadth.errors import DataContractError, InsufficientCoverageError
from market_breadth.models import Settings
from market_breadth.pipeline.backfill import (
    load_persisted_result,
    result_to_cache_payload,
    trading_date_offset,
)
from market_breadth.pipeline.common import PipelineResult
from market_breadth.pipeline.common import _prepare_market_inputs
from market_breadth.storage.cache import cache_key, read_cache, validate_cache, write_cache


def _settings() -> Settings:
    return Settings(
        rule_version="rules-v1", data_version="data-v1", source_revision="source-v1",
        price_mode="qfq", ma_windows=(5, 20, 60, 120), percentile_window=20,
        change_windows=(5, 20), min_listing_days=1, coverage_block_below=0.8,
        coverage_warn_below=0.9, low_percentile=0.1, high_percentile=0.9,
        confirm_days=2, arrangement_tolerance=0.01, peak_lookback=20,
        peak_min_drop=0.05, benchmark_names={},
    )


def _persisted_result_payload() -> dict[str, object]:
    frame = pd.DataFrame({"date": ["2026-01-02"]})
    result = PipelineResult(frame, frame, frame, frame, frame, frame, {}, frame)
    return result_to_cache_payload(result)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cache_key", "wrong-key"),
        ("schema_version", "schema-v2"),
        ("data_contract_version", "data-v2"),
        ("params", {"kind": "other"}),
        ("date_start", "2026-01-02"),
        ("date_end", "2026-01-01"),
        ("endpoint", "other_endpoint"),
        ("rule_revision", "rules-v2"),
        ("data_revision", "data-v2"),
        ("source_revision", "source-v2"),
    ],
)
def test_load_persisted_result_rejects_any_stale_or_malformed_envelope(
    tmp_path, field: str, value: object,
) -> None:
    settings = _settings()
    path = write_cache(
        tmp_path, "pipeline_result", {"kind": "historical"}, settings.data_version,
        _persisted_result_payload(), date_start="2026-01-01", date_end="2026-01-02",
        rule_revision=settings.rule_version, data_revision=settings.data_version,
        source_revision=settings.source_revision,
    )
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope[field] = value
    path.write_text(json.dumps(envelope), encoding="utf-8")

    assert load_persisted_result(tmp_path, settings) is None


def test_load_persisted_result_rejects_malformed_payload(tmp_path) -> None:
    settings = _settings()
    path = write_cache(
        tmp_path, "pipeline_result", {"kind": "historical"}, settings.data_version,
        {"not": "a result"}, date_start="2026-01-01", date_end="2026-01-02",
        rule_revision=settings.rule_version, data_revision=settings.data_version,
        source_revision=settings.source_revision,
    )

    assert load_persisted_result(tmp_path, settings) is None


def test_load_persisted_result_rejects_non_object_json_root(tmp_path) -> None:
    settings = _settings()
    entries = tmp_path / "entries"
    entries.mkdir()
    (entries / "non-object.json").write_text("[]", encoding="utf-8")

    assert load_persisted_result(tmp_path, settings) is None
    with pytest.raises(DataContractError, match="JSON object"):
        validate_cache([], "pipeline_result", {"kind": "historical"}, settings.data_version)


def test_cache_identity_includes_revisions_and_date_range(tmp_path) -> None:
    params = {"symbol": "000001.SZ"}
    base = dict(
        rule_revision="rules-v1", data_revision="data-v1", source_revision="source-v1",
        date_start="2026-01-01", date_end="2026-01-31",
    )
    key = cache_key("pipeline_result", params, "data-v1", **base)
    for field, value in {
        "rule_revision": "rules-v2", "data_revision": "data-v2",
        "source_revision": "source-v2", "date_start": "2026-01-02",
        "date_end": "2026-02-01",
    }.items():
        changed = {**base, field: value}
        assert cache_key("pipeline_result", params, "data-v1", **changed) != key

    write_cache(tmp_path, "pipeline_result", params, "data-v1", {"rows": [1]}, **base)
    assert read_cache(tmp_path, "pipeline_result", params, "data-v1", **base) == {"rows": [1]}
    assert read_cache(tmp_path, "pipeline_result", params, "data-v1", **{**base, "source_revision": "source-v2"}) is None


def test_cache_legacy_aliases_round_trip_through_canonical_envelope(tmp_path) -> None:
    params = {"kind": "historical"}
    aliases = {
        "rule_version": "rules-v1", "data_version": "data-v1",
        "source_revision": "source-v1", "start_date": "2026-01-01",
        "end_date": "2026-01-02",
    }

    write_cache(tmp_path, "pipeline_result", params, "data-v1", {"rows": [1]}, **aliases)

    assert read_cache(tmp_path, "pipeline_result", params, "data-v1", **aliases) == {"rows": [1]}


def test_cache_key_changes_with_universe_scope() -> None:
    base = {"kind": "historical", "universes": ["all_a", "hs300"]}
    other = {"kind": "historical", "universes": ["all_a"]}
    assert cache_key("pipeline_result", base, "data-v1") != cache_key("pipeline_result", other, "data-v1")


def test_trading_date_offset_requires_warmup_history() -> None:
    calendar = pd.DataFrame({"date": ["2026-01-02", "2026-01-05"]})
    with pytest.raises(InsufficientCoverageError):
        trading_date_offset(calendar, "2026-01-02", -1)
    with pytest.raises(InsufficientCoverageError):
        trading_date_offset(calendar, "2026-01-04", -1)


def test_prepare_market_inputs_uses_configured_peak_parameters(monkeypatch) -> None:
    calls: list[tuple[int, float]] = []

    def fake_confirm(values, lookback, min_drop):
        calls.append((lookback, min_drop))
        return pd.DataFrame({"confirmed": [True]}, index=values.index)

    monkeypatch.setattr("market_breadth.pipeline.common.confirm_peaks", fake_confirm)
    monkeypatch.setattr("market_breadth.pipeline.common.classify_arrangement", lambda row, tolerance: "aligned")
    derived = pd.DataFrame({
        "date": ["2026-01-02"], "universe": ["all_a"], "ma_window": [20],
        "return_20d": [0.1], "ma20_breadth": [0.7], "ma20_change_5d": [0.1],
        "ma20_change_20d": [0.2], "ma20_percentile": [0.8],
        "ma20_change_5d_percentile": [0.8],
        "ma5_breadth": [0.6], "ma60_breadth": [0.8], "ma120_breadth": [0.9],
    })
    settings = Settings(
        rule_version="rules-v1", data_version="data-v1", source_revision="source-v7",
        price_mode="qfq", ma_windows=(20,), percentile_window=20,
        change_windows=(5, 20), min_listing_days=1, coverage_block_below=0.8,
        coverage_warn_below=0.9, low_percentile=0.1, high_percentile=0.9,
        confirm_days=2, arrangement_tolerance=0.01, peak_lookback=7,
        peak_min_drop=0.13, benchmark_names={},
    )
    got = _prepare_market_inputs(derived, settings)
    assert calls == [(7, 0.13)]
    assert got["peak_decay"].tolist() == [True]
