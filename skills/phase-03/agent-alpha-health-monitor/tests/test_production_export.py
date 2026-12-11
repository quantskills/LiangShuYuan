import importlib.util
import json
import socket
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

from common.pandaai import PandaAIClient
from alpha_health_monitor.scripts.production import (
    HEALTH_SUMMARY_TARGET_ID,
    MetadataError,
    export_build_result,
    query_results,
)


@pytest.fixture(autouse=True)
def require_parquet_engine():
    try:
        import pandas  # noqa: F401
    except ImportError:
        pytest.skip("Parquet engine missing")
    if not any(importlib.util.find_spec(name) for name in ("pyarrow", "fastparquet")):
        pytest.skip("Parquet engine missing")


def _report(*, status="healthy", version="v1", alerts=None, recoveries=None):
    return {
        "schema_version": "2.0",
        "health_status": status,
        "checked_at": "2026-09-12T16:00:00Z",
        "alpha_name": "demo_alpha",
        "version": version,
        "metrics": {"latest_data_date": "2026-09-12"},
        "alerts": alerts or [],
        "recoveries": recoveries or [],
        "trend_report": {"current_mean": 0.0, "active_alert_types": []},
        "audit_log": [],
    }


def _metadata(**overrides):
    value = {
        "build_name": "local-health-build",
        "result_type": "health_summary",
        "result_value": 1.0,
        "data_version": "alpha-health-build.v1",
        "update_time": "2026-09-12T16:00:00Z",
        "alpha_name": "demo_alpha",
        "alpha_version": "v1",
        "trade_date": "2026-09-12",
        "target_id": HEALTH_SUMMARY_TARGET_ID,
        "source_markers": {"source_kind": "unit_test", "fixture": "production"},
    }
    value.update(overrides)
    return value


def test_stable_key_upsert_updates_one_version_date_target(tmp_path):
    path = tmp_path / "BUILD_database.parquet"
    export_build_result(_report(), path, _metadata())
    export_build_result(_report(status="unhealthy", alerts=[{"anomaly_type": "distribution_shift"}]), path,
                        _metadata(result_value=0.0))

    rows = query_results(path)
    assert len(rows) == 1
    assert rows[0]["result_value"] == 0.0
    assert rows[0]["risk_flag"] is True


def test_alpha_version_is_distinct_from_data_version_and_upserts_separately(tmp_path):
    path = tmp_path / "BUILD_database.parquet"
    export_build_result(_report(), path, _metadata(alpha_version="v1"))
    export_build_result(_report(version="v2"), path, _metadata(alpha_version="v2"))

    rows = query_results(path, {"data_version": "alpha-health-build.v1"})
    assert len(rows) == 2
    assert {row["alpha_version"] for row in rows} == {"v1", "v2"}
    assert all(row["data_version"] == "alpha-health-build.v1" for row in rows)


def test_result_json_preserves_alerts_recoveries_trend_and_source_markers(tmp_path):
    alert = {"dedupe_key": "stable", "anomaly_type": "distribution_shift", "affected_count": 4}
    recovery = {"dedupe_key": "stable", "resolved_at": "2026-09-12T16:02:00Z"}
    report = _report(status="unhealthy", alerts=[alert], recoveries=[recovery])
    path = tmp_path / "BUILD_database.parquet"
    export_build_result(report, path, _metadata())

    payload = json.loads(query_results(path)[0]["result_json"])
    assert payload["alerts"] == [alert]
    assert payload["recoveries"] == [recovery]
    assert payload["trend"] == report["trend_report"]
    assert payload["source_markers"]["source_kind"] == "unit_test"
    assert payload["report"]["alerts"] == [alert]


def test_incomplete_metadata_and_invalid_types_fail_clearly(tmp_path):
    path = tmp_path / "BUILD_database.parquet"
    missing = _metadata()
    del missing["data_version"]
    with pytest.raises(MetadataError, match="data_version"):
        export_build_result(_report(), path, missing)
    with pytest.raises(TypeError, match="result_value"):
        export_build_result(_report(), path, _metadata(result_value="not-a-number"))
    with pytest.raises(TypeError, match="result_value"):
        export_build_result(_report(), path, _metadata(result_value=True))
    with pytest.raises(MetadataError, match="trade_date"):
        export_build_result(_report(), path, _metadata(trade_date="not-a-date"))
    with pytest.raises(TypeError, match="risk_flag"):
        export_build_result(_report(), path, _metadata(risk_flag="yes"))
    with pytest.raises(TypeError, match="is_formal_production"):
        export_build_result(_report(), path, _metadata(is_formal_production="false"))


def test_report_identity_cannot_be_overridden_by_metadata(tmp_path):
    path = tmp_path / "BUILD_database.parquet"
    with pytest.raises(MetadataError, match="alpha_name"):
        export_build_result(_report(), path, _metadata(alpha_name="other_alpha"))
    with pytest.raises(MetadataError, match="alpha_version"):
        export_build_result(_report(), path, _metadata(alpha_version="v2"))
    with pytest.raises(MetadataError, match="trade date"):
        export_build_result(_report(), path, _metadata(trade_date="2026-09-13"))


def test_health_summary_target_is_fixed_and_result_type_is_reserved(tmp_path):
    path = tmp_path / "BUILD_database.parquet"
    export_build_result(_report(), path, _metadata())
    assert query_results(path)[0]["target_id"] == HEALTH_SUMMARY_TARGET_ID
    with pytest.raises(MetadataError, match="target_id"):
        export_build_result(_report(), path, _metadata(target_id="arbitrary-target"))
    with pytest.raises(MetadataError, match="result_type"):
        export_build_result(_report(), path, _metadata(result_type="other_build"))


def test_query_is_read_only_and_does_not_call_network_or_monitor(tmp_path):
    path = tmp_path / "BUILD_database.parquet"
    export_build_result(_report(), path, _metadata())
    before = path.stat().st_mtime_ns
    locks_before = set(tmp_path.glob("*.lock"))

    from alpha_health_monitor.scripts import monitor

    with patch.object(monitor, "run", side_effect=AssertionError("monitor.run must not be called")), \
         patch.object(socket, "create_connection", side_effect=AssertionError("network must not be called")), \
         patch.object(urllib.request, "urlopen", side_effect=AssertionError("network must not be called")), \
         patch.object(PandaAIClient, "from_env", side_effect=AssertionError("PandaAIClient.from_env must not be called")):
        rows = query_results(path, {"alpha_name": "demo_alpha"})

    assert len(rows) == 1
    assert path.stat().st_mtime_ns == before
    assert set(tmp_path.glob("*.lock")) == locks_before


def test_parquet_roundtrip_has_fixed_types(tmp_path):
    import pandas as pd

    path = tmp_path / "BUILD_database.parquet"
    export_build_result(_report(), path, _metadata())
    frame = pd.read_parquet(path)
    assert list(frame.columns) == [
        "build_id", "build_name", "result_type", "result_value", "data_version", "update_time",
        "alpha_name", "alpha_version", "trade_date", "target_id", "risk_flag", "result_json",
    ]
    assert str(frame["result_value"].dtype) in {"Float64", "float64"}
    assert str(frame["risk_flag"].dtype) in {"boolean", "bool"}
    assert all(str(frame[column].dtype).startswith("string") for column in frame.columns
               if column not in {"result_value", "risk_flag"})
    assert query_results(path)[0]["build_id"] == "alpha_health_monitor"
