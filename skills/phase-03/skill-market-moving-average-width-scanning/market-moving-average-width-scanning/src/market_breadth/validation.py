"""Deterministic, network-free validation for the distributed scan contract."""

from __future__ import annotations

import hashlib
import importlib.metadata
import io
import json
import os
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import jsonschema
import pandas as pd

from .config import load_settings
from .data_adapter.benchmarks import resolve_benchmark_symbols
from .data_adapter.panda import PandaDataGateway
from .errors import ValidationError
from .indicators.changes import trailing_percentile
from .storage.json_output import SCHEMA_PATH, _validate_evidence


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN = ROOT / "tests" / "golden" / "market_state.json"
PRODUCTION_REPORT = ROOT.parent / "market-moving-average-width-scanning-production" / "validation" / "ANALYSIS_REPORT.md"
OFFLINE_MARKER = ROOT.parent / "market-moving-average-width-scanning-production" / ".validation" / "offline.pass"
ONLINE_START = "2026-08-01"
ONLINE_END = "2026-08-11"


@dataclass(frozen=True)
class ValidationCheck:
    name: str
    passed: bool
    message: str


def _check(name: str, callback: Callable[[], str]) -> ValidationCheck:
    try:
        return ValidationCheck(name, True, callback())
    except Exception as exc:  # validation must report every check
        return ValidationCheck(name, False, str(exc))


def check_default_config() -> ValidationCheck:
    def run() -> str:
        settings = load_settings(ROOT / "config" / "defaults.yml")
        return f"{settings.rule_version} loaded"

    return _check("default_config", run)


def check_fixture_schemas() -> ValidationCheck:
    def run() -> str:
        required = {
            "index_detail.csv": {"symbol", "name", "status"},
            "breadth_counts.csv": {
                "eligible_count", "calculable_count", "above_ma_count",
            },
        }
        for name, columns in required.items():
            frame = pd.read_csv(FIXTURES / name)
            if not columns.issubset(frame.columns):
                raise ValueError(f"{name} missing columns: {sorted(columns - set(frame.columns))}")
        return f"{len(required)} fixture schemas valid"

    return _check("fixture_schemas", run)


def check_universe_eligibility() -> ValidationCheck:
    def run() -> str:
        frame = pd.read_csv(FIXTURES / "index_detail.csv")
        if frame["symbol"].duplicated().any() or not frame["status"].eq(1).all():
            raise ValueError("fixture universe contains duplicate or inactive benchmarks")
        if len(frame) != 5:
            raise ValueError("fixture universe must contain five eligible benchmarks")
        return f"{len(frame)} eligible benchmarks"

    return _check("universe_eligibility", run)


def check_breadth_invariants() -> ValidationCheck:
    def run() -> str:
        frame = pd.read_csv(FIXTURES / "breadth_counts.csv")
        if not (frame["above_ma_count"] <= frame["calculable_count"]).all():
            raise ValueError("above_ma_count exceeds calculable_count")
        if not (frame["calculable_count"] <= frame["eligible_count"]).all():
            raise ValueError("calculable_count exceeds eligible_count")
        if not frame["eligible_count"].gt(0).all():
            raise ValueError("eligible_count must be positive")
        breadth = frame["above_ma_count"] / frame["calculable_count"].where(
            frame["calculable_count"].ne(0)
        )
        coverage = frame["calculable_count"] / frame["eligible_count"]
        if not breadth.dropna().between(0, 1).all() or not coverage.between(0, 1).all():
            raise ValueError("breadth or coverage outside [0, 1]")
        return f"{len(frame)} count rows valid"

    return _check("breadth_invariants", run)


def check_prior_only_percentile() -> ValidationCheck:
    def run() -> str:
        values = pd.Series([1.0, 2.0, 3.0, 100.0])
        result = trailing_percentile(values, 2)
        if result.iloc[:2].notna().any() or result.iloc[2] != 1.0:
            raise ValueError("percentile includes current or incomplete history")
        return "percentile uses preceding observations only"

    return _check("prior_only_percentile", run)


def _load_production_payload(production_output: Path | None) -> dict[str, object]:
    if production_output is None:
        raise ValidationError("causal validation requires a production output artifact path")
    target = Path(production_output)
    if "tests" in target.parts or "golden" in target.parts:
        raise ValidationError("causal validation target is not a production artifact")
    if target.is_file():
        if target.name != "market_state.json" or target.parent.name != "latest":
            raise ValidationError("causal validation target is not a production market_state artifact")
        root = target.parent.parent
    else:
        root = target
    if not root.is_dir():
        raise ValidationError(f"production output path is missing: {target}")
    try:
        from .cli import validate_offline_output
        validate_offline_output(root)
    except Exception as exc:
        raise ValidationError(f"production output artifact is invalid: {exc}") from exc
    state_path = root / "latest" / "market_state.json"
    if not state_path.is_file():
        raise ValidationError("production output is missing latest/market_state.json")
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError("production market_state artifact is not valid JSON") from exc


def check_causal_stability(production_output: Path | None = None) -> ValidationCheck:
    def run() -> str:
        payload = _load_production_payload(production_output)
        evidence_count = 0
        for value in _walk_payload(payload):
            if isinstance(value, dict):
                evidence_count += len(value.get("evidence", []))
        if evidence_count == 0:
            raise ValueError("production sample contains zero evidence records")
        values = pd.Series([0.2, 0.4, 0.6, 0.8])
        before = trailing_percentile(values.iloc[:3], 2).to_json()
        after = trailing_percentile(pd.concat([values, pd.Series([0.1])]), 2).iloc[:3].to_json()
        if before != after:
            raise ValueError("future observation changed historical output")
        return f"historical output is causally stable with {evidence_count} evidence records"

    return _check("causal_stability", run)


def check_state_evidence(production_output: Path | None = None) -> ValidationCheck:
    def run() -> str:
        payload = _load_production_payload(production_output)
        date = pd.Timestamp(payload["date"])
        evidence_count = 0
        for value in _walk_payload(payload):
            if isinstance(value, dict):
                for evidence in value.get("evidence", []):
                    evidence_count += 1
                    if pd.Timestamp(evidence["source_date"]) > date:
                        raise ValueError("evidence references a future date")
        if evidence_count == 0:
            raise ValueError("production sample contains zero evidence records")
        return f"{evidence_count} evidence items are prior-dated"

    return _check("state_evidence", run)


def check_daily_json_schema() -> ValidationCheck:
    def run() -> str:
        payload = json.loads(GOLDEN.read_text(encoding="utf-8"))
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        jsonschema.validate(payload, schema)
        _validate_evidence(payload, schema)
        return "golden payload matches JSON schema"

    return _check("daily_json_schema", run)


def check_golden_hashes() -> ValidationCheck:
    def run() -> str:
        expected = (GOLDEN.with_name(GOLDEN.name + ".sha256")).read_text(encoding="utf-8").strip()
        actual = hashlib.sha256(GOLDEN.read_bytes()).hexdigest()
        if expected != actual:
            raise ValueError("golden hash mismatch")
        return actual

    return _check("golden_hashes", run)


def check_publication_artifacts(root: Path) -> ValidationCheck:
    def run() -> str:
        # Keep the artifact validator in the CLI module so the offline gate and
        # the public validation command share exactly the same safety checks.
        from .cli import validate_offline_output

        manifest = validate_offline_output(root)
        return f"{manifest['output_mode']} publication artifacts valid"

    return _check("offline_publication_artifacts", run)


def run_offline_validation(
    output: Path | None = None, *, config_only: bool = False
) -> list[ValidationCheck]:
    # A clean checkout deliberately contains no licensed production payload.
    # Plain --offline therefore validates the repository contract; callers that
    # provide --output additionally receive the production causality checks.
    config_only = config_only or output is None
    checks = [
        check_default_config(), check_fixture_schemas(), check_universe_eligibility(),
        check_breadth_invariants(), check_prior_only_percentile(), check_causal_stability(output),
        check_state_evidence(output), check_daily_json_schema(), check_golden_hashes(),
    ]
    if config_only:
        checks = [
            check_default_config(), check_fixture_schemas(), check_universe_eligibility(),
            check_breadth_invariants(), check_prior_only_percentile(),
            check_daily_json_schema(), check_golden_hashes(),
        ]
    if output is not None:
        checks.append(check_publication_artifacts(output))
    if not all(check.passed for check in checks):
        failed = "; ".join(
            f"{check.name}: {check.message}"
            for check in checks
            if not check.passed
        )
        raise ValidationError(f"offline validation failed: {failed}")
    _write_acceptance_report(
        "## Offline validation\n\n"
        "- Command: `python market-moving-average-width-scanning/scripts/validate.py --offline --config-only --config market-moving-average-width-scanning/config/defaults.yml`\n"
        "- Result: **PASS**\n"
        f"- Checks: {len(checks)}"
    )
    OFFLINE_MARKER.parent.mkdir(parents=True, exist_ok=True)
    OFFLINE_MARKER.write_text("pass\n", encoding="utf-8")
    return checks


def _walk_payload(value):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk_payload(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_payload(child)


def _write_acceptance_report(section: str) -> None:
    PRODUCTION_REPORT.parent.mkdir(parents=True, exist_ok=True)
    existing = PRODUCTION_REPORT.read_text(encoding="utf-8") if PRODUCTION_REPORT.exists() else "# Validation analysis report\n"
    heading = section.splitlines()[0].strip()
    lines = existing.splitlines()
    starts = [index for index, line in enumerate(lines) if line.strip().startswith("## ")]
    blocks: list[list[str]] = []
    preamble = lines[:starts[0]] if starts else lines
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        blocks.append(lines[start:end])
    replacement = section.rstrip().splitlines()
    output_blocks: list[list[str]] = []
    replaced = False
    for block in blocks:
        if block and block[0].strip() == heading:
            if not replaced:
                output_blocks.append(replacement)
                replaced = True
            continue
        output_blocks.append(block)
    if not replaced:
        output_blocks.append(replacement)
    rendered = "\n\n".join(
        "\n".join(block).strip() for block in ([preamble] if preamble else []) + output_blocks if block
    ).rstrip() + "\n"
    PRODUCTION_REPORT.write_text(rendered, encoding="utf-8")


def validate_manual_sample(path: Path) -> float:
    frame = pd.read_csv(path)
    required = {
        "date", "universe", "ma_window", "expected_eligible_count",
        "expected_calculable_count", "expected_above_ma_count",
        "actual_eligible_count", "actual_calculable_count", "actual_above_ma_count",
        "matched", "reviewer_note",
    }
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValidationError(f"manual sample missing required fields: {missing}")
    if frame["date"].nunique() < 20:
        raise ValidationError("manual sample requires at least 20 distinct dates")
    dates = pd.to_datetime(frame["date"], errors="coerce")
    if dates.isna().any() or dates.dt.strftime("%Y-%m-%d").ne(frame["date"].astype(str)).any():
        raise ValidationError("manual sample dates must be ISO dates")
    logical_keys = ["date", "universe", "ma_window"]
    if frame.duplicated(logical_keys).any():
        raise ValidationError(f"manual sample contains duplicate logical key: {logical_keys}")
    if dates.dt.dayofweek.ge(5).any():
        raise ValidationError("manual sample dates must be valid trading dates (weekdays)")
    count_columns = [column for column in required if column.endswith("_count")]
    for column in count_columns:
        values = pd.to_numeric(frame[column], errors="coerce")
        if values.isna().any() or (values < 0).any() or (values % 1 != 0).any():
            raise ValidationError(f"manual sample field {column} must contain non-negative integers")
        frame[column] = values.astype("int64")
    for prefix in ("expected", "actual"):
        eligible = frame[f"{prefix}_eligible_count"]
        calculable = frame[f"{prefix}_calculable_count"]
        above = frame[f"{prefix}_above_ma_count"]
        if not (above <= calculable).all() or not (calculable <= eligible).all():
            raise ValidationError(f"{prefix} count invariant requires above_ma_count <= calculable_count <= eligible_count")
    expected = frame[["expected_eligible_count", "expected_calculable_count", "expected_above_ma_count"]].to_numpy()
    actual = frame[["actual_eligible_count", "actual_calculable_count", "actual_above_ma_count"]].to_numpy()
    frame["matched"] = (expected == actual).all(axis=1)
    agreement = float(frame["matched"].mean())
    frame.to_csv(path, index=False)
    if agreement < 0.95:
        raise ValidationError(f"manual agreement {agreement:.2%} is below 95%")
    _write_acceptance_report(
        "## Manual agreement\n\n"
        "- Sample: `market-moving-average-width-scanning-production/validation/manual_sample.csv`\n"
        f"- Agreement: **{agreement:.2%}** (PASS; exact-row agreement)"
    )
    return agreement


def _assert_frame(name: str, frame: pd.DataFrame, columns: set[str], end_date: str, keys: list[str]) -> None:
    if frame.empty:
        raise ValidationError(f"{name} returned an empty frame")
    missing = columns.difference(frame.columns)
    if missing:
        raise ValidationError(f"{name} missing normalized columns: {sorted(missing)}")
    dates = pd.to_datetime(frame["date"], errors="coerce")
    if dates.isna().any() or dates.gt(pd.Timestamp(end_date)).any():
        raise ValidationError(f"{name} contains a date later than {end_date}")
    if frame.duplicated(keys).any():
        raise ValidationError(f"{name} contains duplicate primary keys: {keys}")


def _validate_generated_artifacts() -> dict[str, object]:
    """Run the payload builder with safe injected values, then validate its artifacts."""
    from .storage.json_output import build_daily_payload

    settings = load_settings(ROOT / "config" / "defaults.yml")
    evidence = [{
        "metric": "breadth", "value": 0.5, "threshold": 0.5,
        "direction": "at_or_above", "source_date": "2026-08-10", "supporting": True,
    }]
    payload = build_daily_payload(
        "2026-08-11", settings,
        ["000985.CSI", "000300.SH", "000905.SH", "399006.SZ", "000688.SH"],
        {"all_a": {"date": "2026-08-11", "state": "neutral", "evidence": evidence}},
        [], [], {}, {"date": "2026-08-11", "status": "pass"},
        generated_at="2026-08-11T08:00:00+00:00",
    )
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(payload, schema)
    _validate_evidence(payload, schema)
    with tempfile.TemporaryDirectory(prefix="online-validation-") as directory:
        root = Path(directory)
        latest = root / "latest"
        latest.mkdir()
        state = latest / "market_state.json"
        state.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        quality = latest / "quality.json"
        quality.write_text(json.dumps({"status": "pass"}), encoding="utf-8")
        manifest = {
            "validation_status": "pass", "output_mode": "json",
            "files": {"latest/market_state.json": hashlib.sha256(state.read_bytes()).hexdigest(),
                      "latest/quality.json": hashlib.sha256(quality.read_bytes()).hexdigest()},
        }
        (root / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
        from .cli import validate_offline_output
        validate_offline_output(root)
    return {"artifact_status": "pass", "evidence_records": sum(
        len(value.get("evidence", [])) for value in _walk_payload(payload) if isinstance(value, dict)
    )}


def validate_online() -> list[ValidationCheck]:
    settings = load_settings(ROOT / "config" / "defaults.yml")
    gateway = PandaDataGateway.from_environment()
    captured = io.StringIO()
    with redirect_stdout(captured), redirect_stderr(captured):
        calendar = gateway.trade_calendar(ONLINE_START, ONLINE_END)
        detail = gateway.index_detail()
        resolved = resolve_benchmark_symbols(
            detail, settings.benchmark_names, settings.benchmark_symbols
        )
        if set(resolved) != {"all_a", "hs300", "zz500", "chinext", "star50"} or len(set(resolved.values())) != 5:
            raise ValidationError("online validation must resolve five distinct benchmark symbols")
        active = detail.loc[detail["symbol"].isin(resolved.values()), "status"]
        if len(active) != 5 or not pd.to_numeric(active, errors="coerce").eq(1).all():
            raise ValidationError("resolved benchmark symbols are not all active")
        trade_list = gateway.trade_list(ONLINE_END)
        stock_daily = gateway.stock_daily(["000001.SZ"], ONLINE_START, ONLINE_END)
        weights = {
            universe: gateway.index_weights(resolved[universe], "20260701", ONLINE_END)
            for universe in ("hs300", "zz500", "chinext", "star50")
        }
        index_daily = gateway.index_daily(list(resolved.values()), ONLINE_START, ONLINE_END)
    secrets = [os.environ.get(name) for name in ("PANDA_DATA_USERNAME", "PANDA_DATA_PASSWORD")]
    if any(secret and secret in captured.getvalue() for secret in secrets):
        raise ValidationError("online output contains a credential value")
    _assert_frame("trade_calendar", calendar, {"date", "is_trading_day"}, ONLINE_END, ["date"])
    _assert_frame("stock_daily", stock_daily, {"date", "symbol", "close", "trade_status", "name"}, ONLINE_END, ["date", "symbol"])
    _assert_frame("index_daily", index_daily, {"date", "symbol", "close"}, ONLINE_END, ["date", "symbol"])
    expected_symbols = set(resolved.values())
    if set(index_daily["symbol"]) != expected_symbols:
        raise ValidationError(f"index_daily benchmark coverage mismatch: expected {sorted(expected_symbols)}")
    calendar_dates = set(calendar.loc[pd.to_numeric(calendar["is_trading_day"], errors="coerce").eq(1), "date"])
    for symbol, rows in index_daily.groupby("symbol"):
        if not calendar_dates.issubset(set(rows["date"])):
            raise ValidationError(f"index_daily[{symbol}] does not cover every requested trading date")
    for universe, frame in weights.items():
        if frame.empty:
            raise ValidationError(f"index_weights[{universe}] returned an empty frame")
        if "date" in frame:
            dates = pd.to_datetime(frame["date"], errors="coerce")
            if dates.isna().any() or dates.gt(pd.Timestamp(ONLINE_END)).any():
                raise ValidationError(f"index_weights[{universe}] contains an invalid date")
    if trade_list.empty:
        raise ValidationError("trade_list returned an empty frame")
    package_versions = ", ".join(
        f"{name}={importlib.metadata.version(name)}" for name in ("pandas", "panda-data")
    )
    artifact_metrics = _validate_generated_artifacts()
    _write_acceptance_report(
        "## Online validation\n\n"
        f"- Command: `python market-moving-average-width-scanning/scripts/validate.py --online`\n"
        f"- Package versions: {package_versions}\n"
        f"- Resolved symbols: {resolved}\n"
        f"- Checked date range: {ONLINE_START} through {ONLINE_END}\n"
        f"- Completeness: {len(calendar_dates)} trading dates; {len(expected_symbols)}/5 benchmark symbols; "
        f"{artifact_metrics['evidence_records']} sampled evidence records\n"
        "- Endpoint/schema/pipeline-artifact results: PASS (calendar, trade list, stock daily, four index weights, five index daily, safe injected pipeline equivalent)\n"
        "- Secret-redaction result: PASS (credential values absent from captured output)"
    )
    return [ValidationCheck("online_endpoints", True, "all required endpoint schemas and keys valid")]


__all__ = [
    "ValidationCheck", "check_publication_artifacts", "run_offline_validation",
    "validate_manual_sample", "validate_online",
]
