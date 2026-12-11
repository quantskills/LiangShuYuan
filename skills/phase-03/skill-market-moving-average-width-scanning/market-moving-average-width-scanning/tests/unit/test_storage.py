import json
from pathlib import Path

import pandas as pd
import pytest

from market_breadth.models import Settings
from market_breadth.storage.cache import cache_key, read_cache, write_cache
from market_breadth.storage.json_output import build_daily_payload, write_daily_payload
from market_breadth.storage.parquet import read_table, write_partition
from market_breadth.errors import DataContractError


def breadth_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-08-11", "2026-08-11"]),
            "universe": ["all_a", "all_a"],
            "ma_window": [5, 20],
            "breadth": [0.5, 0.6],
        }
    )


@pytest.fixture
def golden_market_state() -> dict[str, object]:
    path = Path(__file__).parents[1] / "golden" / "market_state.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def market_state_schema() -> dict[str, object]:
    path = Path(__file__).parents[2] / "references" / "market_state.schema.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_partition_round_trip_preserves_primary_key(tmp_path) -> None:
    write_partition(breadth_fixture(), tmp_path, table="breadth", date="2026-08-11")
    got = read_table(tmp_path, "breadth")
    assert not got.duplicated(["date", "universe", "ma_window"]).any()


def test_partition_rejects_rows_from_another_date(tmp_path) -> None:
    frame = breadth_fixture().copy()
    frame.loc[1, "date"] = pd.Timestamp("2026-08-12")
    with pytest.raises(DataContractError, match="partition date"):
        write_partition(frame, tmp_path, table="breadth", date="2026-08-11")


def test_empty_partition_still_rejects_invalid_calendar_date(tmp_path) -> None:
    empty = breadth_fixture().iloc[0:0]
    with pytest.raises(DataContractError, match="partition date"):
        write_partition(empty, tmp_path, table="breadth", date="2026-02-30")


def test_partition_cleans_tempfile_when_conversion_fails(tmp_path, monkeypatch) -> None:
    import market_breadth.storage.parquet as parquet

    def fail_conversion(*args, **kwargs):
        raise RuntimeError("conversion failed")

    class FailingTable:
        from_pandas = staticmethod(fail_conversion)

    monkeypatch.setattr(parquet.pa, "Table", FailingTable)
    with pytest.raises(RuntimeError, match="conversion failed"):
        write_partition(breadth_fixture(), tmp_path, table="breadth", date="2026-08-11")
    assert not list(tmp_path.rglob(".*.tmp"))


def test_partition_enforces_canonical_column_types(tmp_path) -> None:
    invalid = breadth_fixture().assign(breadth=["0.5", "0.6"])
    with pytest.raises(DataContractError, match="breadth"):
        write_partition(invalid, tmp_path, table="breadth", date="2026-08-11")


def test_read_rejects_inconsistent_partition_schemas(tmp_path) -> None:
    write_partition(breadth_fixture(), tmp_path, table="breadth", date="2026-08-11")
    next_day = breadth_fixture().assign(date=pd.Timestamp("2026-08-12"), extra=[1, 2])
    with pytest.raises(DataContractError, match="unexpected"):
        write_partition(next_day, tmp_path, table="breadth", date="2026-08-12")


def test_partition_writes_and_checks_contract_metadata(tmp_path) -> None:
    path = write_partition(breadth_fixture(), tmp_path, table="breadth", date="2026-08-11")
    metadata = pd.read_parquet(path).attrs
    assert metadata == {}
    import pyarrow.parquet as pq

    arrow_metadata = pq.read_schema(path).metadata
    assert arrow_metadata[b"market_breadth.table"] == b"breadth"
    assert arrow_metadata[b"market_breadth.partition_date"] == b"2026-08-11"
    assert json.loads(arrow_metadata[b"market_breadth.primary_key"]) == ["date", "universe", "ma_window"]
    assert b"market_breadth.schema" in arrow_metadata


def test_partition_uses_exact_canonical_physical_field_order(tmp_path) -> None:
    reordered = breadth_fixture()[["breadth", "ma_window", "universe", "date"]]
    path = write_partition(reordered, tmp_path, table="breadth", date="2026-08-11")
    import pyarrow.parquet as pq

    assert pq.read_schema(path).names == ["date", "universe", "ma_window", "breadth"]


def test_read_rejects_persisted_reordered_physical_fields(tmp_path) -> None:
    import pyarrow.parquet as pq

    path = write_partition(breadth_fixture(), tmp_path, table="breadth", date="2026-08-11")
    original = pq.ParquetFile(path).read()
    reordered = original.select(["breadth", "date", "universe", "ma_window"])
    pq.write_table(reordered.replace_schema_metadata(original.schema.metadata), path)
    with pytest.raises(DataContractError, match="order"):
        read_table(tmp_path, "breadth")


@pytest.mark.parametrize("metadata_key, metadata_value, message", [
    (b"market_breadth.primary_key", b'["date"]', "primary-key"),
    (b"market_breadth.schema", b'[]', "schema"),
])
def test_read_rejects_incomplete_stored_contract_metadata(
    tmp_path, metadata_key, metadata_value, message
) -> None:
    import pyarrow.parquet as pq

    path = write_partition(breadth_fixture(), tmp_path, table="breadth", date="2026-08-11")
    table = pq.ParquetFile(path).read()
    metadata = dict(table.schema.metadata or {})
    metadata[metadata_key] = metadata_value
    pq.write_table(table.replace_schema_metadata(metadata), path)
    with pytest.raises(DataContractError, match=message):
        read_table(tmp_path, "breadth")


def test_read_rejects_invalid_empty_partition_directory(tmp_path) -> None:
    (tmp_path / "breadth" / "date=2026-02-30").mkdir(parents=True)
    with pytest.raises(DataContractError, match="partition date"):
        read_table(tmp_path, "breadth")


def test_atomic_writes_use_distinct_temp_names(tmp_path, monkeypatch) -> None:
    cache_temps = []
    real_cache_replace = __import__("market_breadth.storage.cache", fromlist=["os"]).os.replace
    cache_module = __import__("market_breadth.storage.cache", fromlist=["os"])

    def record_cache_replace(source, target):
        cache_temps.append(Path(source).name)
        real_cache_replace(source, target)

    monkeypatch.setattr(cache_module.os, "replace", record_cache_replace)
    write_cache(tmp_path, "stock_daily", {"date": "20260811"}, "real-v1", {"rows": [1]})
    write_cache(tmp_path, "stock_daily", {"date": "20260812"}, "real-v1", {"rows": [2]})
    assert len(set(cache_temps)) == 2

    parquet_temps = []
    parquet_module = __import__("market_breadth.storage.parquet", fromlist=["os"])
    real_parquet_replace = parquet_module.os.replace

    def record_parquet_replace(source, target):
        parquet_temps.append(Path(source).name)
        real_parquet_replace(source, target)

    monkeypatch.setattr(parquet_module.os, "replace", record_parquet_replace)
    write_partition(breadth_fixture(), tmp_path, table="breadth", date="2026-08-11")
    next_day = breadth_fixture().assign(date=pd.Timestamp("2026-08-12"))
    write_partition(next_day, tmp_path, table="breadth", date="2026-08-12")
    assert len(set(parquet_temps)) == 2


def test_cache_write_and_read_are_atomic_and_contract_bound(tmp_path) -> None:
    path = write_cache(tmp_path, "stock_daily", {"date": "20260811"}, "real-v1", {"rows": [1]})
    assert path.name.endswith(".json")
    assert read_cache(tmp_path, "stock_daily", {"date": "20260811"}, "real-v1") == {"rows": [1]}
    assert read_cache(tmp_path, "stock_daily", {"date": "20260811"}, "real-v2") is None
    assert not list(tmp_path.rglob("*.tmp"))


def test_daily_json_matches_schema(golden_market_state, market_state_schema, tmp_path) -> None:
    settings = Settings(
        rule_version=golden_market_state["rule_version"], data_version=golden_market_state["data_version"],
        price_mode=golden_market_state["price_mode"], ma_windows=(5, 20, 60, 120), percentile_window=250,
        change_windows=(5, 20), min_listing_days=60, coverage_block_below=0.8, coverage_warn_below=0.9,
        low_percentile=0.1, high_percentile=0.9, confirm_days=2, arrangement_tolerance=0.02,
        peak_lookback=20, peak_min_drop=0.1, benchmark_names={},
    )
    payload = build_daily_payload(
        golden_market_state["date"], settings, golden_market_state["benchmark_symbols"],
        golden_market_state["universes"], golden_market_state["index_comparison"],
        golden_market_state["pairwise_spreads"], golden_market_state["cross_universe_state"],
        golden_market_state["data_quality"],
        generated_at=golden_market_state["generated_at"],
    )
    assert payload == golden_market_state
    output = tmp_path / "market-state-golden.json"
    repeat = tmp_path / "market-state-golden-repeat.json"
    write_daily_payload(payload, market_state_schema, output)
    write_daily_payload(payload, market_state_schema, repeat)
    assert json.loads(output.read_text(encoding="utf-8")) == golden_market_state
    assert output.read_bytes() == repeat.read_bytes()
    golden_path = Path(__file__).parents[1] / "golden" / "market_state.json"
    assert output.read_bytes() == golden_path.read_bytes()


def test_json_canonicalizes_mapping_order_and_sets(golden_market_state, market_state_schema, tmp_path) -> None:
    payload = dict(golden_market_state)
    payload["benchmark_symbols"] = {"000905.SH", "000300.SH"}
    payload["data_quality"] = {"date": "2026-08-11", "status": "pass", "evidence": []}
    from market_breadth.storage.json_output import write_daily_payload

    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    write_daily_payload(payload, market_state_schema, first)
    reordered = {key: payload[key] for key in reversed(list(payload))}
    write_daily_payload(reordered, market_state_schema, second)
    assert first.read_bytes() == second.read_bytes()


def test_json_and_csv_atomic_writes_use_distinct_temp_names(tmp_path, monkeypatch) -> None:
    import market_breadth.storage.json_output as json_output
    import market_breadth.storage.parquet as parquet

    json_temps = []
    real_json_replace = json_output.os.replace

    def record_json_replace(source, target):
        json_temps.append(Path(source).name)
        real_json_replace(source, target)

    monkeypatch.setattr(json_output.os, "replace", record_json_replace)
    payload = {"date": "2026-08-11"}
    schema = {"type": "object", "properties": {"date": {"type": "string"}}}
    json_output.write_daily_payload(payload, schema, tmp_path / "result.json")
    json_output.write_daily_payload(payload, schema, tmp_path / "result.json")
    assert len(set(json_temps)) == 2

    csv_temps = []
    real_csv_replace = parquet.os.replace

    def record_csv_replace(source, target):
        csv_temps.append(Path(source).name)
        real_csv_replace(source, target)

    monkeypatch.setattr(parquet.os, "replace", record_csv_replace)
    parquet.export_csv(tmp_path, "breadth", tmp_path / "result.csv")
    parquet.export_csv(tmp_path, "breadth", tmp_path / "result.csv")
    assert len(set(csv_temps)) == 2


def test_daily_json_rejects_invalid_reference_evidence(golden_market_state) -> None:
    settings = {"data_version": "real-v1", "rule_version": "breadth-rules-v1", "price_mode": "qfq"}
    quality = {"status": "pass", "evidence": [{
        "metric": "ma20_breadth", "value": 0.2, "threshold": 0.3, "direction": "below",
        "source_date": "not-a-date", "supporting": True,
    }]}
    with pytest.raises(Exception, match="date"):
        build_daily_payload(
            golden_market_state["date"], settings, [], {}, [], [], {}, quality,
        )


def test_daily_json_enforces_date_format(golden_market_state) -> None:
    settings = {"data_version": "real-v1", "rule_version": "breadth-rules-v1", "price_mode": "qfq"}
    with pytest.raises(Exception, match="date"):
        build_daily_payload("2026-99-99", settings, [], {}, [], [], {}, {})


@pytest.mark.parametrize("field", ["confidence", "breadth", "coverage"])
def test_daily_json_bounds_nested_numeric_fields(golden_market_state, field) -> None:
    settings = {"data_version": "real-v1", "rule_version": "breadth-rules-v1", "price_mode": "qfq"}
    universes = {"all_a": {"date": "2026-08-11", "state": "neutral", field: 1.01}}
    with pytest.raises(Exception, match=field):
        build_daily_payload("2026-08-11", settings, [], universes, [], [], {}, {"date": "2026-08-11", "status": "pass"})


@pytest.mark.parametrize("missing", ["threshold", "direction"])
def test_daily_json_requires_evidence_threshold_and_direction(golden_market_state, missing) -> None:
    settings = {"data_version": "real-v1", "rule_version": "breadth-rules-v1", "price_mode": "qfq"}
    evidence = {
        "metric": "ma20_breadth", "value": 0.2, "threshold": 0.3, "direction": "below",
        "source_date": "2026-08-11", "supporting": True,
    }
    evidence.pop(missing)
    universes = {"all_a": {"date": "2026-08-11", "state": "neutral", "evidence": [evidence]}}
    with pytest.raises(Exception, match=missing):
        build_daily_payload("2026-08-11", settings, [], universes, [], [], {}, {"date": "2026-08-11", "status": "pass"})


@pytest.mark.parametrize("value", [float("inf"), float("-inf")])
def test_json_output_converts_infinities_to_null(tmp_path, value) -> None:
    from market_breadth.storage.json_output import write_daily_payload

    output = tmp_path / "finite.json"
    schema = {"type": "object", "required": ["value"], "properties": {"value": {}}}
    write_daily_payload({"value": value}, schema, output)
    assert output.read_text(encoding="utf-8").strip() == '{\n  "value": null\n}'


def test_daily_json_requires_nested_record_date(golden_market_state) -> None:
    settings = {"data_version": "real-v1", "rule_version": "breadth-rules-v1", "price_mode": "qfq"}
    with pytest.raises(Exception, match="date"):
        build_daily_payload("2026-08-11", settings, [], {"all_a": {"state": "neutral"}}, [], [], {}, {})


def test_cache_key_changes_with_data_contract_version() -> None:
    assert cache_key("stock_daily", {"date": "20260811"}, "real-v1") != cache_key(
        "stock_daily", {"date": "20260811"}, "real-v2"
    )
