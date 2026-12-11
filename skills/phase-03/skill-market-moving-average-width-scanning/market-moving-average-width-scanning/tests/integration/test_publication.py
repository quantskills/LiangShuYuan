from __future__ import annotations

import json

import pandas as pd
import pytest

from market_breadth.errors import PublicationError
from market_breadth.pipeline.common import PipelineResult
import market_breadth.storage.publisher as publisher
from market_breadth.storage.publisher import publish_result


def _result(marker: str = "new", *, duplicate: bool = False) -> PipelineResult:
    date = pd.Timestamp("2026-08-11")
    membership = pd.DataFrame({"date": [date], "universe": ["all_a"], "symbol": [marker]})
    breadth = pd.DataFrame({"date": [date], "universe": ["all_a"], "ma_window": [20], "breadth": [0.5]})
    derived = pd.DataFrame({"date": [date], "universe": ["all_a"], "ma_window": [20], "value": [0.5]})
    universes = ("all_a", "hs300", "zz500", "chinext", "star50")
    states = pd.DataFrame({
        "date": [date] * 5, "universe": list(universes),
        "rule_version": ["rules-v1"] * 5, "state": ["unknown"] * 5,
    })
    comparison = pd.DataFrame({
        "date": [date] * 5, "benchmark_index": [f"IDX{i}" for i in range(5)],
        "status": ["aligned"] * 5,
    })
    spreads = pd.DataFrame({"date": [date], "left_index": ["hs300"], "right_index": ["zz500"], "value": [0.0]})
    if duplicate:
        states = pd.concat([states, states], ignore_index=True)
    payload = {
        "date": "2026-08-11", "data_version": "data-v1", "rule_version": "rules-v1",
        "price_mode": "qfq", "generated_at": "2026-08-11T08:00:00+00:00",
        "benchmark_symbols": [f"IDX{i}" for i in range(5)],
        "universes": {
            universe: {"date": "2026-08-11", "state": "unknown"}
            for universe in universes
        },
        "index_comparison": [
            {"date": "2026-08-11", "benchmark_index": f"IDX{i}", "status": "aligned"}
            for i in range(5)
        ],
        "pairwise_spreads": [], "cross_universe_state": {},
        "data_quality": {"date": "2026-08-11", "status": "pass"},
    }
    return PipelineResult(
        membership, breadth, derived, states, comparison, spreads,
        {"2026-08-11": payload}, pd.DataFrame(),
        source_revision="source-v7", start_date="2026-08-01", end_date="2026-08-11",
    )


def test_failed_validation_preserves_previous_latest(tmp_path) -> None:
    publish_result(_result("old"), tmp_path)
    previous = tmp_path / "latest/market_state.json"
    saved = json.loads(previous.read_text())
    saved["marker"] = "old"
    previous.write_text(json.dumps(saved))

    with pytest.raises(PublicationError):
        publish_result(_result("new", duplicate=True), tmp_path)

    assert json.loads((tmp_path / "latest/market_state.json").read_text())["marker"] == "old"


def test_manifest_contains_range_revision_and_matching_checksums(tmp_path) -> None:
    publish_result(_result(), tmp_path)
    manifest = json.loads((tmp_path / "MANIFEST.json").read_text())

    assert manifest["source_revision"] == "source-v7"
    assert manifest["start_date"] == "2026-08-01"
    assert manifest["end_date"] == "2026-08-11"
    assert set(manifest["files"]) == {
        "latest/market_state.json", "latest/report.md", "latest/quality.json",
        "history/universe_membership.parquet", "history/breadth.parquet",
        "history/derived_indicators.parquet", "history/market_states.parquet",
        "history/index_comparison.parquet", "history/pairwise_spreads.parquet",
    }
    for relative, checksum in manifest["files"].items():
        assert checksum == publisher._sha256(tmp_path / relative)


def test_failure_after_history_replacement_restores_all_publication_targets(tmp_path, monkeypatch) -> None:
    publish_result(_result("old"), tmp_path)
    before = {
        relative: (tmp_path / relative).read_bytes()
        for relative in ("MANIFEST.json", "latest/market_state.json", "history/breadth.parquet")
    }
    monkeypatch.setattr(publisher, "write_manifest_last", lambda *_args: (_ for _ in ()).throw(RuntimeError("manifest failed")))

    with pytest.raises(PublicationError):
        publish_result(_result("new"), tmp_path)

    assert {relative: (tmp_path / relative).read_bytes() for relative in before} == before


def test_first_publication_failure_removes_latest_history_and_manifest(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(publisher, "write_manifest_last", lambda *_args: (_ for _ in ()).throw(RuntimeError("manifest failed")))

    with pytest.raises(PublicationError):
        publish_result(_result(), tmp_path)

    assert not (tmp_path / "latest").exists()
    assert not (tmp_path / "history").exists()
    assert not (tmp_path / "MANIFEST.json").exists()


def test_publish_rejects_parquet_that_fails_canonical_reread(tmp_path, monkeypatch) -> None:
    real_read = publisher.pd.read_parquet

    def duplicate_rows(path, *args, **kwargs):
        frame = real_read(path, *args, **kwargs)
        return pd.concat([frame, frame], ignore_index=True)

    monkeypatch.setattr(publisher.pd, "read_parquet", duplicate_rows)
    with pytest.raises(PublicationError, match="duplicate primary key"):
        publish_result(_result(), tmp_path)


@pytest.mark.parametrize("mutation, message", [
    (lambda frame: frame.assign(unexpected=1), "schema"),
    (lambda frame: frame.rename(columns={frame.columns[-1]: "wrong_column"}), "schema"),
])
def test_publish_rejects_extra_or_wrong_reread_parquet_schema(
    tmp_path, monkeypatch, mutation, message,
) -> None:
    real_read = publisher.pd.read_parquet

    def mutate_schema(path, *args, **kwargs):
        return mutation(real_read(path, *args, **kwargs))

    monkeypatch.setattr(publisher.pd, "read_parquet", mutate_schema)
    with pytest.raises(PublicationError, match=message):
        publish_result(_result(), tmp_path)


def test_publish_acquires_exclusive_lock_for_full_operation(tmp_path, monkeypatch) -> None:
    operations = []
    real_flock = publisher.fcntl.flock

    def record_flock(handle, operation):
        operations.append(operation)
        return real_flock(handle, operation)

    monkeypatch.setattr(publisher.fcntl, "flock", record_flock)
    publish_result(_result(), tmp_path)

    assert operations == [publisher.fcntl.LOCK_EX, publisher.fcntl.LOCK_UN]


def test_publish_json_mode_keeps_valid_json_manifest_subset(tmp_path) -> None:
    publish_result(_result(), tmp_path, output_mode="json")
    manifest = json.loads((tmp_path / "MANIFEST.json").read_text())
    assert set(manifest["files"]) == {"latest/market_state.json", "latest/quality.json"}
    assert (tmp_path / "latest/market_state.json").is_file()
    assert not (tmp_path / "latest/report.md").exists()
    assert not any((tmp_path / "history").iterdir())


@pytest.mark.parametrize("mode, expected", [
    ("markdown", {"latest/report.md"}),
    ("parquet", {
        "history/universe_membership.parquet", "history/breadth.parquet",
        "history/derived_indicators.parquet", "history/market_states.parquet",
        "history/index_comparison.parquet", "history/pairwise_spreads.parquet",
    }),
])
def test_publish_non_json_modes_do_not_require_market_state(tmp_path, mode, expected) -> None:
    publish_result(_result(), tmp_path, output_mode=mode)
    manifest = json.loads((tmp_path / "MANIFEST.json").read_text())
    assert set(manifest["files"]) == expected
    assert manifest["output_mode"] == mode


def test_manifest_mode_publishes_manifest_only(tmp_path) -> None:
    publish_result(_result(), tmp_path, output_mode="manifest")
    manifest = json.loads((tmp_path / "MANIFEST.json").read_text())
    assert manifest["output_mode"] == "manifest"
    assert manifest["files"] == {}
    assert not any((tmp_path / "latest").iterdir())


def test_manifest_mode_has_no_unexpected_artifact_set(tmp_path) -> None:
    publish_result(_result(), tmp_path, output_mode="json")
    (tmp_path / "latest" / "report.md").write_text("unexpected", encoding="utf-8")
    manifest = json.loads((tmp_path / "MANIFEST.json").read_text())
    manifest["files"]["latest/report.md"] = publisher._sha256(tmp_path / "latest/report.md")
    (tmp_path / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="artifact set"):
        from market_breadth.cli import validate_offline_output
        validate_offline_output(tmp_path)
