from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alpha_health_monitor.scripts.monitor import (  # noqa: E402
    InputValidationError,
    ParquetUnavailable,
    read_parquet,
    run,
    validate_input,
    write_json,
    write_parquet,
)
from alpha_health_monitor.scripts.baseline import (  # noqa: E402
    BaselineExistsError,
    BaselineValidationError,
    load_baseline,
    register_baseline,
)
from alpha_health_monitor.scripts.runner import (  # noqa: E402
    map_result_rows,
    run_cycles,
    run_once,
)


def _rows(date_value: str = "2026-09-04", version: str = "v1", values=(1.0, 1.2)):
    return [
        {
            "alpha_name": "demo_alpha",
            "version": version,
            "data_date": date_value,
            "asset_id": asset,
            "factor_value": value,
            "signal": signal,
        }
        for asset, value, signal in zip(("A", "B"), values, ("buy", "hold"))
    ]


class AlphaHealthMonitorTests(unittest.TestCase):
    def _require_parquet_dependency(self):
        try:
            import pandas  # noqa: F401
        except ImportError:
            self.skipTest("Parquet dependency unavailable")
        try:
            import pyarrow  # noqa: F401
        except ImportError:
            try:
                import fastparquet  # noqa: F401
            except ImportError:
                self.skipTest("Parquet dependency unavailable")

    def test_healthy_and_strict_input(self):
        rows = _rows()
        report = run(
            rows,
            {
                "as_of": "2026-09-05",
                "checked_at": "2026-09-05T08:00:00Z",
                "expected_version": "v1",
                "baseline": {"mean": 1.1, "std": 0.1, "signal_count": 2},
            },
        )
        self.assertEqual(report["health_status"], "healthy")
        self.assertEqual(report["metrics"]["coverage"], 1.0)
        self.assertEqual(len(report["alerts"]), 0)
        validate_input(rows)
        with self.assertRaises(TypeError):
            validate_input([{**rows[0], "factor_value": "bad"}])
        with self.assertRaises(InputValidationError):
            validate_input([])

    def test_all_data_quality_checks_are_reported(self):
        rows = _rows(date_value="2026-09-01", version="v1", values=(5.0, 5.0))
        rows.append({**rows[0], "asset_id": "A"})
        rows.append({**rows[0], "asset_id": "C", "factor_value": "bad"})
        rows.append({"alpha_name": "demo_alpha", "version": "v1", "data_date": "2026-09-01", "asset_id": "D"})
        report = run(
            rows,
            {
                "as_of": "2026-09-05",
                "checked_at": "2026-09-05T08:00:00Z",
                "max_age_days": 1,
                "expected_assets": ["A", "B", "C", "D"],
                "min_coverage": 0.75,
                "expected_version": "v2",
                "baseline": {"mean": 0.0, "std": 0.1, "signal_count": 2},
                "mean_z_threshold": 1.0,
                "allowed_signals": ["buy", "hold"],
            },
        )
        alert_types = {item["anomaly_type"] for item in report["alerts"]}
        self.assertTrue(
            {
                "staleness",
                "completeness",
                "type_invalid",
                "duplicate",
                "coverage_low",
                "distribution_shift",
                "version_mismatch",
            }.issubset(alert_types)
        )
        self.assertEqual(report["metrics"]["duplicate_key_count"], 1)
        self.assertGreater(report["metrics"]["validation_issue_count"], 0)

    def test_dedup_escalation_recovery_and_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "alerts.json"
            audit_path = Path(directory) / "audit.jsonl"
            bad_config = {
                "as_of": "2026-09-05",
                "max_age_days": None,
                "checked_at": "2026-09-05T08:00:00Z",
                "state_path": state_path,
                "audit_path": audit_path,
                "baseline": {"mean": 0.0, "std": 1.0},
                "mean_z_threshold": 1.0,
                "escalate_after": 2,
            }
            first = run(_rows(values=(5.0, 5.0)), bad_config)
            second = run(_rows(values=(5.0, 5.0)), {**bad_config, "checked_at": "2026-09-05T09:00:00Z"})
            self.assertEqual(len(first["alerts"]), 1)
            self.assertEqual(len(second["alerts"]), 1)
            self.assertEqual(second["alerts"][0]["consecutive_count"], 2)
            self.assertEqual(second["alerts"][0]["alert_level"], "critical")
            self.assertTrue(state_path.exists())

            recovered = run(
                _rows(values=(0.0, 0.0)),
                {
                    **bad_config,
                    "checked_at": "2026-09-05T10:00:00Z",
                    "baseline": {"mean": 0.0, "std": 1.0},
                },
            )
            self.assertEqual(recovered["health_status"], "healthy")
            self.assertEqual(len(recovered["recoveries"]), 1)
            self.assertTrue(any(item["event"] == "alert_recovered" for item in recovered["audit_log"]))
            self.assertGreaterEqual(len(audit_path.read_text(encoding="utf-8").splitlines()), 3)

    def test_json_and_optional_parquet_output(self):
        report = run(_rows(), {"as_of": "2026-09-05", "max_age_days": 1})
        with tempfile.TemporaryDirectory() as directory:
            json_path = Path(directory) / "report.json"
            write_json(report, json_path)
            self.assertEqual(json.loads(json_path.read_text(encoding="utf-8"))["health_status"], "healthy")
            parquet_path = Path(directory) / "report.parquet"
            try:
                import pandas  # noqa: F401

                try:
                    import pyarrow  # noqa: F401
                except ImportError:
                    import fastparquet  # noqa: F401
            except ImportError:
                with self.assertRaises(ParquetUnavailable):
                    write_parquet(report, parquet_path)
            else:
                write_parquet(report, parquet_path)
                self.assertTrue(parquet_path.exists())

    def test_daily_baseline_counts_and_quantiles_do_not_pool_rows(self):
        history = []
        for date_value in ("20260910", "2026-09-11", "2026-09-12"):
            history.append(
                [
                    {
                        "alpha_name": "daily_alpha",
                        "version": "v1",
                        "data_date": date_value,
                        "asset_id": asset,
                        "factor_value": value,
                        "signal": signal,
                    }
                    for asset, value, signal in zip(
                        ("A", "B", "C", "D"), (-0.925, -0.25, 0.25, 0.925), ("buy", "sell", "hold", "hold")
                    )
                ]
            )
        with tempfile.TemporaryDirectory() as directory:
            registry_path = Path(directory) / "registry.json"
            entry = register_baseline(history, "daily_alpha", "v1", registry_path)
            statistics = entry["statistics"]
            self.assertEqual(statistics["history_total_rows"], 12)
            self.assertEqual(statistics["signal_count"], 4)
            self.assertEqual(statistics["signal_count_mean"], 4)
            self.assertEqual(statistics["signal_count_median"], 4)
            self.assertEqual(statistics["active_signal_count"], 2)
            self.assertEqual(statistics["active_signal_count_mean"], 2)
            self.assertEqual(statistics["active_signal_count_median"], 2)
            report = run(
                history[-1],
                {
                    "alpha_name": "daily_alpha",
                    "version": "v1",
                    "expected_data_date": "2026-09-12",
                    "as_of": "2026-09-12",
                    "checked_at": "2026-09-12T16:00:00Z",
                    "max_age_days": None,
                    "registry_path": registry_path,
                },
            )
            self.assertEqual(report["health_status"], "healthy")
            self.assertFalse(
                {item["anomaly_type"] for item in report["alerts"]}
                & {"signal_count_change", "active_signal_count_change", "quantile_shift"}
            )
            self.assertEqual(load_baseline(registry_path, "daily_alpha", "v1")["version"], "v1")
            with self.assertRaises(BaselineExistsError):
                register_baseline(history, "daily_alpha", "v1", registry_path)

    def test_baseline_rejects_normalized_duplicate_date_and_dtype_drift(self):
        first = _rows(date_value="2026-09-10", values=(1.0, 2.0))
        second = _rows(date_value="2026-09-11", values=(1, 2))
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(BaselineValidationError):
                register_baseline([first, second], "demo_alpha", "v1", Path(directory) / "registry.json")
            duplicate = _rows(date_value="20260910")
            with self.assertRaises(BaselineValidationError):
                register_baseline([first, duplicate], "demo_alpha", "v1", Path(directory) / "duplicate.json")

    def test_record_key_is_stable_but_observation_id_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            base = {
                "alpha_name": "stable_alpha",
                "version": "v1",
                "expected_data_date": "2026-09-10",
                "as_of": "2026-09-10",
                "max_age_days": None,
                "baseline": {"mean": 0.0, "std": 1.0},
                "mean_z_threshold": 3.0,
                "escalate_after": 100,
                "state_path": state_path,
            }
            row = {
                "alpha_name": "stable_alpha",
                "version": "v1",
                "data_date": "2026-09-10",
                "asset_id": "A",
                "factor_value": 4.0,
                "signal": "buy",
            }
            first = run([row], {**base, "observation_id": "batch-a", "checked_at": "2026-09-10T16:00:00Z"})
            repeated = run([row], {**base, "observation_id": "batch-a", "checked_at": "2026-09-10T16:01:00Z"})
            next_poll = run([row], {**base, "observation_id": "batch-b", "checked_at": "2026-09-10T16:02:00Z"})
            self.assertEqual(len(next_poll["alert_state"]["records"]), 1)
            self.assertEqual(repeated["alerts"][0]["occurrence_count"], first["alerts"][0]["occurrence_count"])
            self.assertEqual(next_poll["alerts"][0]["occurrence_count"], 2)
            healthy = run(
                [{**row, "data_date": "2026-09-11", "factor_value": 0.0}],
                {
                    **base,
                    "expected_data_date": "2026-09-11",
                    "as_of": "2026-09-11",
                    "observation_id": "batch-c",
                    "checked_at": "2026-09-11T16:00:00Z",
                },
            )
            self.assertFalse(healthy["recoveries"])
            self.assertTrue(all(item["status"] != "open" for item in healthy["alert_state"]["incidents"].values()))
            day_three = run(
                [{**row, "data_date": "2026-09-12"}],
                {
                    **base,
                    "expected_data_date": "2026-09-12",
                    "as_of": "2026-09-12",
                    "observation_id": "batch-d",
                    "checked_at": "2026-09-12T16:00:00Z",
                    "alert_state": healthy["alert_state"],
                },
            )
            self.assertEqual(day_three["alerts"][0]["consecutive_count"], 1)
            self.assertEqual(day_three["alerts"][0]["alert_level"], "warning")

    def test_duration_escalation_and_zero_std_are_json_safe(self):
        rows = _rows(values=(4.0, 4.0))
        config = {
            "as_of": "2026-09-04",
            "max_age_days": None,
            "baseline": {"mean": 0.0, "std": 1.0},
            "mean_z_threshold": 3.0,
            "escalate_after": 100,
            "escalate_after_seconds": 60,
        }
        first = run(rows, {**config, "observation_id": "a", "checked_at": "2026-09-04T16:00:00Z"})
        second = run(
            rows,
            {
                **config,
                "alert_state": first["alert_state"],
                "observation_id": "b",
                "checked_at": "2026-09-04T16:02:00Z",
            },
        )
        self.assertEqual(second["alerts"][0]["alert_level"], "critical")
        self.assertEqual(second["alerts"][0]["duration_seconds"], 120.0)
        zero_std = run(
            _rows(values=(0.0, 1.0)),
            {
                "as_of": "2026-09-04",
                "max_age_days": None,
                "baseline": {"mean": 0.0, "std": 0.0},
                "std_ratio_bounds": [0.0, 1.0],
            },
        )
        json.dumps(zero_std, ensure_ascii=False, allow_nan=False)
        std_alert = next(item for item in zero_std["alerts"] if item["scope"] == "std")
        self.assertIsNone(std_alert["current_value"]["std_ratio"])
        self.assertTrue(std_alert["current_value"]["zero_baseline_nonzero_current"])

    def test_runner_alias_extensions_real_parquet_and_bounded_trend(self):
        self._require_parquet_dependency()
        import pandas as pd

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "production.parquet"
            pd.DataFrame(
                [
                    {
                        "factor_name": "runner_alpha",
                        "data_version": "v1",
                        "trade_date": "2026-09-12",
                        "ts_code": "000001.SZ",
                        "factor_value": 0.1,
                        "signal": 1,
                        "update_time": "2026-09-12T07:00:00Z",
                        "run_id": "batch-1",
                        "source_kind": "production",
                    },
                    {
                        "factor_name": "runner_alpha",
                        "data_version": "v1",
                        "trade_date": "2026-09-12",
                        "ts_code": "600000.SH",
                        "factor_value": -0.1,
                        "signal": -1,
                        "update_time": "2026-09-12T07:00:00Z",
                        "run_id": "batch-1",
                        "source_kind": "production",
                    },
                ]
            ).to_parquet(input_path, index=False)
            mapped = map_result_rows(pd.read_parquet(input_path).to_dict(orient="records"))
            self.assertEqual(mapped[0]["alpha_name"], "runner_alpha")
            self.assertEqual(mapped[0]["asset_id"], "000001.SZ")
            self.assertEqual(mapped[0]["source_kind"], "production")
            self.assertNotIn("factor_name", mapped[0])
            manifest = {
                "alpha_name": "runner_alpha",
                "version": "v1",
                "expected_data_date": "2026-09-12",
                "due_at": "2026-09-12T08:00:00Z",
                "input_path": str(input_path),
                "output_dir": str(root / "output"),
                "config": {"max_age_days": None, "active_signals": [1, -1], "trend_window": 2},
            }
            reports = run_cycles(manifest, cycles=2, poll_seconds=0)
            self.assertEqual(len(reports), 2)
            output_dir = root / "output"
            health_rows = read_parquet(output_dir / "BUILD_database.parquet")
            self.assertTrue(health_rows)
            self.assertEqual(len(pd.read_parquet(output_dir / "BUILD_database.parquet").columns), 30)
            trend = json.loads((output_dir / "health_trend.json").read_text(encoding="utf-8"))
            self.assertEqual(len(trend["points"]), 2)
            with self.assertRaises(ValueError):
                run_cycles(manifest, cycles=1.5, poll_seconds=0)
            with self.assertRaises(ValueError):
                run_cycles(manifest, watch=True, poll_seconds=0)
            missing_manifest = {**manifest, "input_path": str(root / "missing.json")}
            missing = run_once(missing_manifest, checked_at="2026-09-12T09:00:00Z")
            self.assertEqual(missing["runner"]["input_status"], "missing")
            self.assertTrue(any(item["anomaly_type"] == "overdue" for item in missing["alerts"]))

    def test_parquet_preserves_scalar_alert_values(self):
        self._require_parquet_dependency()
        report = run(
            _rows(values=(2.0, 2.0), version="v1"),
            {
                "as_of": "2026-09-04",
                "max_age_days": None,
                "expected_version": "v2",
                "baseline": {"mean": 0.0, "std": 1.0, "signal_count": 3},
            },
        )
        with tempfile.TemporaryDirectory() as directory:
            parquet_path = Path(directory) / "scalar.parquet"
            write_parquet(report, parquet_path)
            rows = read_parquet(parquet_path)
            signal_row = next(item for item in rows if item.get("anomaly_type") == "signal_count_change")
            version_row = next(item for item in rows if item.get("anomaly_type") == "version_mismatch")
            self.assertEqual(signal_row["current_value_json"], "2")
            self.assertEqual(version_row["historical_baseline_json"], '"v2"')


if __name__ == "__main__":
    unittest.main()
