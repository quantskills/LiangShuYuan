from datetime import date
import json
import os

import pandas as pd
import pytest

import market_breadth.cli as cli
from market_breadth.pipeline.common import PipelineResult


class CalendarGateway:
    def __init__(self, frame: pd.DataFrame) -> None:
        self.frame = frame
        self.calls = []

    def trade_calendar(self, start_date: str, end_date: str) -> pd.DataFrame:
        self.calls.append((start_date, end_date))
        return self.frame.copy()


def test_default_date_is_last_completed_calendar_day() -> None:
    gateway = CalendarGateway(pd.DataFrame({"date": ["2026-08-10", "2026-08-11", "2026-08-13"]}))
    assert cli.resolve_completed_trading_date(gateway, today=date(2026, 8, 13)) == "2026-08-11"


def test_default_date_skips_prior_holiday_marked_non_trading() -> None:
    gateway = CalendarGateway(pd.DataFrame({
        "date": ["2026-08-10", "2026-08-11", "2026-08-12"],
        "is_trading_day": [1, 0, 1],
    }))
    assert cli.resolve_completed_trading_date(gateway, today=date(2026, 8, 12)) == "2026-08-10"


def test_default_date_is_offline_safe_with_injected_calendar() -> None:
    gateway = CalendarGateway(pd.DataFrame({"date": ["2026-08-11"]}))
    assert cli.resolve_completed_trading_date(gateway, today=date(2026, 8, 12)) == "2026-08-11"
    assert gateway.calls


def test_requested_range_rejects_reversed_and_non_trading_endpoints() -> None:
    calendar = pd.DataFrame({"date": ["2026-08-10", "2026-08-11"]})
    with pytest.raises(ValueError, match="start date must not be after end date"):
        cli.validate_requested_range("2026-08-11", "2026-08-10", calendar)
    with pytest.raises(ValueError, match="trading day"):
        cli.validate_requested_range("2026-08-09", "2026-08-11", calendar)


def test_requested_range_rejects_current_date_even_when_calendar_contains_it() -> None:
    calendar = pd.DataFrame({"date": ["2026-08-11", "2026-08-12"], "is_trading_day": [1, 1]})
    with pytest.raises(ValueError, match="completed trading day"):
        cli.validate_requested_range("2026-08-12", "2026-08-12", calendar, today=date(2026, 8, 12))


def test_requested_range_rejects_calendar_non_trading_rows() -> None:
    calendar = pd.DataFrame({"date": ["2026-08-11"], "is_trading_day": [0]})
    with pytest.raises(ValueError, match="completed trading day"):
        cli.validate_requested_range("2026-08-11", "2026-08-11", calendar, today=date(2026, 8, 12))


def test_offline_output_validation_checks_manifest_checksums(tmp_path) -> None:
    output = tmp_path / "output"
    output.mkdir()
    (output / "MANIFEST.json").write_text(json.dumps({"files": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="manifest"):
        cli.validate_offline_output(output)


def test_offline_output_validation_rejects_unlisted_files(tmp_path) -> None:
    output = tmp_path / "output"
    latest = output / "latest"
    latest.mkdir(parents=True)
    report = latest / "report.md"
    report.write_text("# Valid report\n", encoding="utf-8")
    (latest / "unexpected.txt").write_text("not published", encoding="utf-8")
    manifest = {
        "validation_status": "pass",
        "output_mode": "markdown",
        "files": {"latest/report.md": cli._sha256(report)},
    }
    (output / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="unexpected.*latest/unexpected.txt"):
        cli.validate_offline_output(output)


@pytest.mark.parametrize("entry_kind", ["directory", "fifo"])
def test_offline_output_validation_rejects_unexpected_nonregular_entries(tmp_path, entry_kind) -> None:
    output = tmp_path / "output"
    latest = output / "latest"
    latest.mkdir(parents=True)
    report = latest / "report.md"
    report.write_text("# Valid report\n", encoding="utf-8")
    manifest = {
        "validation_status": "pass",
        "output_mode": "markdown",
        "files": {"latest/report.md": cli._sha256(report)},
    }
    (output / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    extra = latest / "unexpected"
    if entry_kind == "directory":
        extra.mkdir()
    else:
        os.mkfifo(extra)

    with pytest.raises(ValueError, match="unexpected.*latest/unexpected"):
        cli.validate_offline_output(output)


def test_offline_output_validation_rejects_dangling_lock_symlink(tmp_path) -> None:
    output = tmp_path / "output"
    output.mkdir()
    (output / ".publish.lock").symlink_to(tmp_path / "missing.lock")

    with pytest.raises(ValueError, match="publish.lock"):
        cli.validate_offline_output(output)


@pytest.mark.parametrize("unexpected", ["unexpected.txt", "unexpected-dir"])
def test_offline_output_validation_rejects_unexpected_root_entries(tmp_path, unexpected) -> None:
    output = tmp_path / "output"
    latest = output / "latest"
    latest.mkdir(parents=True)
    report = latest / "report.md"
    report.write_text("# Valid report\n", encoding="utf-8")
    manifest = {
        "validation_status": "pass",
        "output_mode": "markdown",
        "files": {"latest/report.md": cli._sha256(report)},
    }
    (output / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    extra = output / unexpected
    if unexpected.endswith("-dir"):
        extra.mkdir()
    else:
        extra.write_text("not published", encoding="utf-8")

    with pytest.raises(ValueError, match="unexpected root"):
        cli.validate_offline_output(output)


def test_offline_output_validation_allows_publisher_lock(tmp_path) -> None:
    output = tmp_path / "output"
    latest = output / "latest"
    latest.mkdir(parents=True)
    report = latest / "report.md"
    report.write_text("# Valid report\n", encoding="utf-8")
    manifest = {
        "validation_status": "pass",
        "output_mode": "markdown",
        "files": {"latest/report.md": cli._sha256(report)},
    }
    (output / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    (output / ".publish.lock").touch()

    assert cli.validate_offline_output(output) == manifest


def test_offline_output_validation_rejects_symlink_manifest(tmp_path) -> None:
    output = tmp_path / "output"
    output.mkdir()
    target = tmp_path / "manifest.json"
    target.write_text(json.dumps({"validation_status": "pass", "files": {"latest/report.md": "bad"}}), encoding="utf-8")
    (output / "MANIFEST.json").symlink_to(target)
    with pytest.raises(ValueError, match="manifest"):
        cli.validate_offline_output(output)


def test_malformed_config_is_operational_exit_one(tmp_path) -> None:
    config = tmp_path / "bad.yml"
    config.write_text("ma_windows: [broken", encoding="utf-8")
    assert cli.main_validate(["--offline", "--config", str(config)]) == cli.EXIT_OPERATIONAL


def test_controlled_exit_codes_are_stable() -> None:
    assert cli.EXIT_VALIDATION == 2
    assert cli.EXIT_OPERATIONAL == 1


def test_online_provider_failure_is_controlled_operational_exit(monkeypatch) -> None:
    from panda_data.exceptions import ServiceError

    monkeypatch.setattr(
        "market_breadth.validation.validate_online",
        lambda: (_ for _ in ()).throw(ServiceError("provider unavailable", code=500001)),
    )
    assert cli.main_validate(["--online"]) == cli.EXIT_OPERATIONAL


def test_calculate_result_universe_filter_removes_unselected_rows() -> None:
    from market_breadth.pipeline.common import filter_result_universes

    rows = pd.DataFrame({"date": ["2026-08-11", "2026-08-11"], "universe": ["all_a", "hs300"]})
    result = PipelineResult(
        rows, rows, rows, rows, rows, pd.DataFrame(),
        {"2026-08-11": {"date": "2026-08-11", "universes": {
            "all_a": {"date": "2026-08-11", "state": "unknown"},
            "hs300": {"date": "2026-08-11", "state": "unknown"},
        }}},
        rows,
    )
    filtered = filter_result_universes(result, ("hs300",))
    assert set(filtered.breadth["universe"]) == {"hs300"}
    assert set(filtered.daily_payloads["2026-08-11"]["universes"]) == {"hs300"}


def test_daily_scan_forwards_selected_universes(monkeypatch, tmp_path) -> None:
    gateway = CalendarGateway(pd.DataFrame({"date": ["2026-08-11"]}))
    captured = {}

    def fake_daily(*args, **kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("market_breadth.pipeline.daily.run_daily", fake_daily)
    args = cli.build_scan_parser().parse_args([
        "daily", "--date", "2026-08-11", "--universes", "hs300,zz500",
    ])
    cli._scan_args(args, gateway, object())
    assert captured["universes"] == ("hs300", "zz500")


def test_backfill_scan_forwards_range_and_universes(monkeypatch) -> None:
    gateway = CalendarGateway(pd.DataFrame({"date": ["2026-08-10", "2026-08-11"]}))
    captured = {}

    def fake_backfill(*args, **kwargs):
        captured.update({"start": args[2], "end": args[3], **kwargs})
        return object()

    monkeypatch.setattr("market_breadth.pipeline.backfill.run_backfill", fake_backfill)
    monkeypatch.setattr(cli, "replace", lambda settings, **changes: settings)
    args = cli.build_scan_parser().parse_args([
        "backfill", "--start-date", "2026-08-10", "--end-date", "2026-08-11",
        "--universes", "all_a,hs300",
    ])
    cli._scan_args(args, gateway, object())
    assert captured["start"] == "2026-08-10"
    assert captured["end"] == "2026-08-11"
    assert captured["universes"] == ("all_a", "hs300")


def test_prepare_manual_sample_creates_review_template(tmp_path) -> None:
    path = tmp_path / "sample.csv"
    assert cli.prepare_manual_sample(path, sample_size=20, seed=7) == path
    frame = pd.read_csv(path)
    assert len(frame) == 20
    assert set(cli.MANUAL_SAMPLE_COLUMNS).issubset(frame.columns)


def test_manual_sample_requires_dates_and_exact_agreement(tmp_path) -> None:
    path = tmp_path / "sample.csv"
    cli.prepare_manual_sample(path, sample_size=20, seed=7)
    frame = pd.read_csv(path)
    for column in ("expected_eligible_count", "expected_calculable_count", "expected_above_ma_count"):
        frame[column] = 1
    for column in ("actual_eligible_count", "actual_calculable_count", "actual_above_ma_count"):
        frame[column] = 1
    frame.to_csv(path, index=False)
    assert cli.validate_manual_sample(path) == 1.0


def test_manual_sample_rejects_weekend_and_duplicate_logical_keys(tmp_path) -> None:
    path = tmp_path / "sample.csv"
    cli.prepare_manual_sample(path, sample_size=20, seed=7)
    frame = pd.read_csv(path)
    frame["date"] = pd.date_range("2026-01-05", periods=20, freq="B").strftime("%Y-%m-%d")
    frame.loc[:, "expected_eligible_count"] = 10
    frame.loc[:, "expected_calculable_count"] = 9
    frame.loc[:, "expected_above_ma_count"] = 8
    frame.loc[:, "actual_eligible_count"] = 10
    frame.loc[:, "actual_calculable_count"] = 9
    frame.loc[:, "actual_above_ma_count"] = 8
    frame.loc[1, "date"] = frame.loc[0, "date"]
    frame = pd.concat([frame, frame.iloc[[2]]], ignore_index=True)
    frame.loc[20, "date"] = "2026-02-02"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="duplicate logical key"):
        cli.validate_manual_sample(path)


def test_manual_sample_rejects_count_invariant_violation(tmp_path) -> None:
    path = tmp_path / "sample.csv"
    cli.prepare_manual_sample(path, sample_size=20, seed=7)
    frame = pd.read_csv(path)
    frame["date"] = pd.date_range("2026-01-05", periods=20, freq="B").strftime("%Y-%m-%d")
    frame.loc[:, ["expected_eligible_count", "actual_eligible_count"]] = 10
    frame.loc[:, ["expected_calculable_count", "actual_calculable_count"]] = 11
    frame.loc[:, ["expected_above_ma_count", "actual_above_ma_count"]] = 8
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="calculable_count"):
        cli.validate_manual_sample(path)


def test_consistency_validation_detects_breadth_mismatch(tmp_path) -> None:
    backfill = tmp_path / "backfill"
    daily = tmp_path / "daily"
    for root in (backfill, daily):
        (root / "history").mkdir(parents=True)
    left = pd.DataFrame({"date": ["2026-08-10", "2026-08-11"], "universe": ["all_a", "all_a"], "ma_window": [20, 20], "breadth": [0.5, 0.6]})
    right = left.copy()
    right.loc[1, "breadth"] = 0.7
    left.to_parquet(backfill / "history/breadth.parquet", index=False)
    right.to_parquet(daily / "history/breadth.parquet", index=False)
    with pytest.raises(ValueError, match="consistency"):
        cli.validate_consistency(backfill, daily, latest_days=2)


def test_consistency_validation_rejects_missing_table(tmp_path) -> None:
    backfill = tmp_path / "backfill"
    daily = tmp_path / "daily"
    for root in (backfill, daily):
        (root / "history").mkdir(parents=True)
    frame = pd.DataFrame({"date": ["2026-08-10", "2026-08-11"], "universe": ["all_a", "all_a"], "ma_window": [20, 20], "breadth": [0.5, 0.6]})
    frame.to_parquet(backfill / "history/breadth.parquet", index=False)
    with pytest.raises(ValueError, match="missing table"):
        cli.validate_consistency(backfill, daily, latest_days=2)


def test_public_main_validate_returns_argparse_code() -> None:
    assert cli.main_validate(["--offline", "--not-an-option"]) == 2


def test_public_main_scan_returns_argparse_code() -> None:
    assert cli.main_scan(["daily", "--not-an-option"]) == 2


def test_offline_without_output_validates_clean_checkout_contract() -> None:
    assert cli.main_validate(["--offline"]) == cli.EXIT_SUCCESS


def test_offline_config_only_mode_does_not_require_production_artifacts(capsys) -> None:
    assert cli.main_validate([
        "--offline", "--config", "market-moving-average-width-scanning/config/defaults.yml",
        "--config-only",
    ]) == cli.EXIT_SUCCESS
    assert "offline validation: PASS" in capsys.readouterr().out


def test_offline_output_path_validates_publication_artifacts(tmp_path, capsys) -> None:
    output = tmp_path / "malformed-publication"
    output.mkdir()

    assert cli.main_validate(["--offline", "--output", str(output)]) == cli.EXIT_VALIDATION
    report = capsys.readouterr().out
    assert "offline_publication_artifacts" in report
    assert "manifest is missing" in report


def test_offline_failure_reports_each_check_message(monkeypatch) -> None:
    import market_breadth.validation as validation

    monkeypatch.setattr(
        validation,
        "check_fixture_schemas",
        lambda: validation.ValidationCheck(
            "fixture_schemas", False, "fixture has malformed publication columns"
        ),
    )

    with pytest.raises(validation.ValidationError, match="fixture has malformed publication columns"):
        validation.run_offline_validation()


def test_backfill_anniversary_start_normalizes_to_completed_calendar_date() -> None:
    calendar = pd.DataFrame({
        "date": ["2023-08-11", "2023-08-12", "2023-08-13", "2023-08-14"],
        "is_trading_day": [1, 0, 0, 1],
    })
    assert cli.normalize_backfill_start("2023-08-13", "2023-08-14", calendar) == "2023-08-11"


def test_offline_validation_rejects_symlink_publication_directories(tmp_path) -> None:
    output = tmp_path / "output"
    output.mkdir()
    target = tmp_path / "latest-target"
    target.mkdir()
    (output / "latest").symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="latest"):
        cli.validate_offline_output(output)


def test_offline_validation_rejects_recursive_symlink(tmp_path) -> None:
    output = tmp_path / "output"
    output.mkdir()
    latest = output / "latest"
    latest.mkdir()
    target = tmp_path / "target.txt"
    target.write_text("x", encoding="utf-8")
    (latest / "nested-link").symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        cli.validate_offline_output(output)
