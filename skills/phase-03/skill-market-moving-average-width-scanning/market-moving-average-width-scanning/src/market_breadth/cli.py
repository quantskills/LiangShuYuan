"""Command-line parsers and safe entry points for market breadth scans."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
from dataclasses import replace
from datetime import date as date_type, timedelta
from pathlib import Path
from typing import Sequence

import jsonschema
import pandas as pd
from panda_data.exceptions import PandaDataError, ServiceError

from market_breadth.errors import (
    AuthenticationError,
    ConfigurationError,
    DataContractError,
    InsufficientCoverageError,
    PublicationError,
    ValidationError,
)


UNIVERSES = ("all_a", "hs300", "zz500", "chinext", "star50")
OUTPUT_MODES = ("all", "json", "markdown", "parquet", "manifest")
MANUAL_SAMPLE_COLUMNS = (
    "date", "universe", "ma_window", "expected_eligible_count", "expected_calculable_count",
    "expected_above_ma_count", "actual_eligible_count", "actual_calculable_count",
    "actual_above_ma_count", "matched", "reviewer_note",
)
EXIT_SUCCESS = 0
EXIT_OPERATIONAL = 1
EXIT_VALIDATION = 2


def iso_date(value: str) -> str:
    try:
        return date_type.fromisoformat(value).isoformat()
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def parse_universes(value: str) -> str:
    universes = tuple(item.strip() for item in value.split(",") if item.strip())
    invalid = sorted(set(universes).difference(UNIVERSES))
    if not universes or invalid or len(set(universes)) != len(universes):
        raise argparse.ArgumentTypeError(
            "universes must be a comma-separated list of: " + ",".join(UNIVERSES)
        )
    return ",".join(universes)


def _universe_tuple(value: str) -> tuple[str, ...]:
    return tuple(value.split(","))


class _ScanParser(argparse.ArgumentParser):
    def parse_args(self, args=None, namespace=None):
        parsed = super().parse_args(args, namespace)
        if parsed.command == "daily" and parsed.recompute_start_date and not parsed.revision_reason:
            self.error("--revision-reason is required with --recompute-start-date")
        return parsed


class _ValidateParser(argparse.ArgumentParser):
    def parse_args(self, args=None, namespace=None):
        parsed = super().parse_args(args, namespace)
        if parsed.consistency is not None and parsed.daily_output is None:
            self.error("--daily-output is required with --consistency")
        if parsed.prepare_manual_sample is not None and parsed.seed is None:
            self.error("--seed is required with --prepare-manual-sample")
        return parsed


def _scan_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, default=None, metavar="PATH")
    parser.add_argument("--output-dir", type=Path, default=None, metavar="DIR")
    parser.add_argument("--output-mode", choices=OUTPUT_MODES, default="all")
    parser.add_argument("--universes", type=parse_universes, default=",".join(UNIVERSES))


def build_scan_parser() -> argparse.ArgumentParser:
    parser = _ScanParser(prog="scan.py", description="Run validated market breadth scans.")
    commands = parser.add_subparsers(dest="command", required=True)
    backfill = commands.add_parser("backfill", help="scan a completed trading-date range")
    _scan_common(backfill)
    backfill.add_argument("--start-date", type=iso_date)
    backfill.add_argument("--end-date", type=iso_date)
    backfill.add_argument("--percentile-window", type=int, choices=(120, 250, 500), default=250)
    daily = commands.add_parser("daily", help="scan one completed trading date")
    _scan_common(daily)
    daily.add_argument("--date", type=iso_date)
    daily.add_argument("--recompute-start-date", type=iso_date)
    daily.add_argument("--revision-reason")
    return parser


def build_validate_parser() -> argparse.ArgumentParser:
    parser = _ValidateParser(prog="validate.py", description="Validate market breadth data and publications.")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--offline", action="store_true", help="validate local files without network access")
    modes.add_argument("--online", action="store_true", help="validate configuration and calendar access")
    modes.add_argument("--consistency", type=Path, metavar="BACKFILL_DIR")
    modes.add_argument("--prepare-manual-sample", type=Path, metavar="OUTPUT_CSV")
    modes.add_argument("--manual-sample", type=Path, metavar="INPUT_CSV")
    parser.add_argument("--config", type=Path, default=None, metavar="PATH")
    parser.add_argument("--output", type=Path, default=None, metavar="DIR")
    parser.add_argument(
        "--config-only", action="store_true",
        help="run offline checks that need no production artifacts",
    )
    parser.add_argument("--daily-output", type=Path)
    parser.add_argument("--latest-days", type=int, default=20)
    parser.add_argument("--sample-size", type=int, default=20)
    parser.add_argument("--seed", type=int)
    return parser


def _default_config_path() -> Path:
    return Path(__file__).resolve().parents[2] / "config" / "defaults.yml"


def _checked_file(path: Path, label: str) -> Path:
    if not isinstance(path, Path) or path.exists() and (path.is_dir() or path.is_symlink()):
        raise ValueError(f"{label} must be a regular file path")
    return path


def _checked_directory(path: Path, label: str) -> Path:
    if not isinstance(path, Path):
        raise ValueError(f"{label} must be a directory path")
    if path.exists() and (not path.is_dir() or path.is_symlink()):
        raise ValueError(f"{label} must be a directory")
    return path


def resolve_completed_trading_date(gateway, *, today: date_type | None = None) -> str:
    current = today or date_type.today()
    start = (current - timedelta(days=14)).isoformat()
    calendar = gateway.trade_calendar(start, current.isoformat())
    if not isinstance(calendar, pd.DataFrame) or "date" not in calendar:
        raise ValueError("gateway calendar must contain a date column")
    dates = pd.to_datetime(calendar["date"], errors="coerce")
    if dates.isna().any():
        raise ValueError("gateway calendar contains invalid dates")
    if "is_trading_day" in calendar:
        trading = pd.to_numeric(calendar["is_trading_day"], errors="coerce").eq(1)
    else:
        trading = pd.Series(True, index=calendar.index)
    completed = sorted(set(dates.loc[trading & dates.dt.date.lt(current)].dt.strftime("%Y-%m-%d")))
    if not completed:
        raise ValueError("gateway calendar contains no completed trading day")
    return completed[-1]


def validate_requested_range(
    start_date: str,
    end_date: str,
    calendar: pd.DataFrame,
    *,
    today: date_type | None = None,
) -> tuple[str, str]:
    start = iso_date(start_date)
    end = iso_date(end_date)
    if start > end:
        raise ValueError("start date must not be after end date")
    if not isinstance(calendar, pd.DataFrame) or "date" not in calendar:
        raise ValueError("calendar must contain a date column")
    parsed = pd.to_datetime(calendar["date"], errors="coerce")
    if parsed.isna().any():
        raise ValueError("range endpoints must be completed trading days")
    if "is_trading_day" in calendar:
        trading = pd.to_numeric(calendar["is_trading_day"], errors="coerce").eq(1)
    else:
        trading = pd.Series(True, index=calendar.index)
    current = today or date_type.today()
    dates = parsed.dt.strftime("%Y-%m-%d")
    completed = set(dates.loc[trading & parsed.dt.date.lt(current)])
    if start not in completed or end not in completed:
        raise ValueError("range endpoints must be completed trading days")
    return start, end


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_offline_output(root: Path) -> dict[str, object]:
    root = _checked_directory(root, "output")
    allowed_root_entries = {
        "MANIFEST.json", "MANIFEST.example.json", "SKILL.md", ".publish.lock",
        ".validation", "latest", "history", "validation", "entries",
    }
    unexpected_root_entries = (
        sorted(path.name for path in root.iterdir() if path.name not in allowed_root_entries)
        if root.exists()
        else []
    )
    if unexpected_root_entries:
        raise ValueError(
            "output contains unexpected root entries: "
            + ", ".join(unexpected_root_entries)
        )
    lock_path = root / ".publish.lock"
    if os.path.lexists(lock_path) and (lock_path.is_symlink() or not lock_path.is_file()):
        raise ValueError(".publish.lock must be a regular file")
    for name in ("latest", "history"):
        directory = root / name
        if directory.is_symlink() or directory.exists() and not directory.is_dir():
            raise ValueError(f"{name} must be a regular directory")
        if directory.is_dir():
            for path in directory.rglob("*"):
                if path.is_symlink():
                    raise ValueError(f"{name} contains a symlink: {path.relative_to(root)}")
                if not path.is_file():
                    raise ValueError(
                        f"filesystem artifact set contains unexpected entry: {path.relative_to(root)}"
                    )
    validation = root / "validation"
    if validation.is_symlink() or validation.exists() and not validation.is_dir():
        raise ValueError("validation must be a regular directory")
    if validation.is_dir():
        allowed_validation = {".gitkeep", "ANALYSIS_REPORT.md", "manual_sample.csv", "sampled_checks.csv"}
        for path in validation.iterdir():
            if path.is_symlink() or not path.is_file() or path.name not in allowed_validation:
                raise ValueError(f"validation contains unexpected entry: {path.name}")
    marker_dir = root / ".validation"
    if marker_dir.is_symlink() or marker_dir.exists() and not marker_dir.is_dir():
        raise ValueError(".validation must be a regular directory")
    if marker_dir.is_dir():
        for path in marker_dir.iterdir():
            if path.is_symlink() or not path.is_file() or path.name != "offline.pass":
                raise ValueError(f".validation contains unexpected entry: {path.name}")
    manifest_path = root / "MANIFEST.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError("manifest is missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("manifest is not valid JSON") from exc
    files = manifest.get("files") if isinstance(manifest, dict) else None
    manifest_only = manifest.get("output_mode") == "manifest"
    if not isinstance(files, dict) or (not files and not manifest_only) or manifest.get("validation_status") != "pass":
        raise ValueError("manifest files must be a non-empty mapping")
    expected_by_mode = {
        "all": {"latest/market_state.json", "latest/report.md", "latest/quality.json", *{f"history/{name}" for name in ("universe_membership.parquet", "breadth.parquet", "derived_indicators.parquet", "market_states.parquet", "index_comparison.parquet", "pairwise_spreads.parquet")}},
        "json": {"latest/market_state.json", "latest/quality.json"},
        "markdown": {"latest/report.md"},
        "parquet": {f"history/{name}" for name in ("universe_membership.parquet", "breadth.parquet", "derived_indicators.parquet", "market_states.parquet", "index_comparison.parquet", "pairwise_spreads.parquet")},
        "manifest": set(),
    }
    mode = manifest.get("output_mode")
    if mode not in expected_by_mode or set(files) != expected_by_mode[mode]:
        raise ValueError("manifest artifact set does not match output mode")
    actual_files = set()
    for name in ("latest", "history"):
        directory = root / name
        if directory.is_dir():
            actual_files.update(
                str(path.relative_to(root))
                for path in directory.rglob("*")
                if path.is_file() and path.name != ".gitkeep"
            )
    unexpected_files = sorted(actual_files - expected_by_mode[mode])
    missing_files = sorted(expected_by_mode[mode] - actual_files)
    if unexpected_files or missing_files:
        details = []
        if unexpected_files:
            details.append(f"unexpected: {', '.join(unexpected_files)}")
        if missing_files:
            details.append(f"missing: {', '.join(missing_files)}")
        raise ValueError("filesystem artifact set does not match output mode (" + "; ".join(details) + ")")
    allowed = {
        "latest/market_state.json", "latest/report.md", "latest/quality.json",
        "history/universe_membership.parquet", "history/breadth.parquet",
        "history/derived_indicators.parquet", "history/market_states.parquet",
        "history/index_comparison.parquet", "history/pairwise_spreads.parquet",
    }
    for relative, checksum in files.items():
        candidate = Path(str(relative))
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError("manifest contains an unsafe path")
        if str(candidate) not in allowed:
            raise ValueError(f"manifest contains an unknown artifact: {relative}")
        path = root / candidate
        if not path.is_file() or path.is_symlink() or not isinstance(checksum, str):
            raise ValueError(f"manifest file is missing or invalid: {relative}")
        if _sha256(path) != checksum:
            raise ValueError(f"manifest checksum mismatch: {relative}")
    state_path = root / "latest" / "market_state.json"
    if state_path.is_file():
        from market_breadth.storage.json_output import SCHEMA_PATH, _validate_evidence
        payload = json.loads(state_path.read_text(encoding="utf-8"))
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        jsonschema.validate(payload, schema)
        _validate_evidence(payload, schema)
    report = root / "latest" / "report.md"
    if report.exists() and (not report.is_file() or not report.read_text(encoding="utf-8").strip()):
        raise ValueError("report is empty or invalid")
    for path in (root / "history").glob("*.parquet") if (root / "history").is_dir() else ():
        try:
            pd.read_parquet(path)
        except Exception as exc:
            raise ValueError(f"invalid parquet artifact: {path.name}") from exc
    return manifest


def prepare_manual_sample(path: Path, *, sample_size: int, seed: int) -> Path:
    path = _checked_file(path, "manual sample output")
    if sample_size <= 0:
        raise ValueError("sample size must be positive")
    rng = random.Random(seed)
    business_days = pd.bdate_range(
        end=pd.Timestamp(date_type.today() - timedelta(days=1)), periods=sample_size * 3,
    )
    offsets = sorted(rng.sample(range(len(business_days)), sample_size))
    frame = pd.DataFrame({
        "date": [business_days[offset].strftime("%Y-%m-%d") for offset in offsets],
        "universe": [UNIVERSES[0]] * sample_size,
        "ma_window": [20] * sample_size,
        "expected_eligible_count": [pd.NA] * sample_size,
        "expected_calculable_count": [pd.NA] * sample_size,
        "expected_above_ma_count": [pd.NA] * sample_size,
        "actual_eligible_count": [pd.NA] * sample_size,
        "actual_calculable_count": [pd.NA] * sample_size,
        "actual_above_ma_count": [pd.NA] * sample_size,
        "matched": [pd.NA] * sample_size,
        "reviewer_note": [""] * sample_size,
    }, columns=MANUAL_SAMPLE_COLUMNS)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return path


def validate_manual_sample(path: Path) -> float:
    path = _checked_file(path, "manual sample")
    if not path.is_file():
        raise ValueError(f"manual sample does not exist: {path}")
    frame = pd.read_csv(path)
    missing = sorted(set(MANUAL_SAMPLE_COLUMNS).difference(frame.columns))
    if missing:
        raise ValueError(f"manual sample missing required fields: {missing}")
    dates = pd.to_datetime(frame["date"], errors="coerce")
    if dates.isna().any() or dates.dt.strftime("%Y-%m-%d").ne(frame["date"].astype(str)).any():
        raise ValueError("manual sample dates must be ISO dates")
    if frame["date"].nunique() < 20:
        raise ValueError("manual sample requires at least 20 distinct dates")
    logical_keys = ["date", "universe", "ma_window"]
    if frame.duplicated(logical_keys).any():
        raise ValueError(f"manual sample contains duplicate logical key: {logical_keys}")
    if dates.dt.dayofweek.ge(5).any():
        raise ValueError("manual sample dates must be valid trading dates (weekdays)")
    count_columns = [column for column in MANUAL_SAMPLE_COLUMNS if column.endswith("_count")]
    for column in count_columns:
        values = pd.to_numeric(frame[column], errors="coerce")
        if values.isna().any() or (values < 0).any() or (values % 1 != 0).any():
            raise ValueError(f"manual sample field {column} must contain non-negative integers")
        frame[column] = values.astype("int64")
    for prefix in ("expected", "actual"):
        eligible = frame[f"{prefix}_eligible_count"]
        calculable = frame[f"{prefix}_calculable_count"]
        above = frame[f"{prefix}_above_ma_count"]
        if not (above <= calculable).all() or not (calculable <= eligible).all():
            raise ValueError(f"{prefix} count invariant requires above_ma_count <= calculable_count <= eligible_count")
    expected = frame[["expected_eligible_count", "expected_calculable_count", "expected_above_ma_count"]]
    actual = frame[["actual_eligible_count", "actual_calculable_count", "actual_above_ma_count"]]
    frame["matched"] = (expected.to_numpy() == actual.to_numpy()).all(axis=1)
    agreement = float(frame["matched"].mean())
    frame.to_csv(path, index=False)
    if agreement < 0.95:
        raise ValueError(f"manual agreement {agreement:.2%} is below 95%")
    return agreement


def _canonical_history(path: Path) -> pd.DataFrame:
    frame = pd.read_parquet(path)
    if "date" not in frame:
        raise ValueError(f"consistency artifact is missing date: {path.name}")
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    if frame["date"].isna().any():
        raise ValueError(f"consistency artifact has invalid dates: {path.name}")
    return frame.sort_values(list(frame.columns), kind="mergesort").reset_index(drop=True)


def validate_consistency(backfill: Path, daily_output: Path, *, latest_days: int) -> None:
    if latest_days <= 0:
        raise ValueError("latest-days must be positive")
    backfill = _checked_directory(backfill, "backfill")
    daily_output = _checked_directory(daily_output, "daily output")
    for root in (backfill, daily_output):
        for name in ("latest", "history"):
            directory = root / name
            if directory.is_symlink() or directory.is_dir() and any(path.is_symlink() for path in directory.rglob("*")):
                raise ValueError(f"consistency {name} directory contains symlink")
    tables = ("universe_membership", "breadth", "derived_indicators", "market_states", "index_comparison", "pairwise_spreads")
    paths = {}
    missing_tables = []
    for table in tables:
        left = backfill / "history" / f"{table}.parquet"
        right = daily_output / "history" / f"{table}.parquet"
        if left.is_file() and right.is_file():
            paths[table] = (left, right)
        else:
            missing_tables.append(table)
    if missing_tables:
        raise ValueError(f"consistency missing table(s): {', '.join(missing_tables)}")
    breadth_left = _canonical_history(paths["breadth"][0]) if "breadth" in paths else _canonical_history(next(iter(paths.values()))[0])
    dates = sorted(breadth_left["date"].unique())[-latest_days:]
    if len(dates) < latest_days:
        raise ValueError("consistency has fewer dates than latest-days")
    for table, (left_path, right_path) in paths.items():
        left = _canonical_history(left_path)
        right = _canonical_history(right_path)
        left = left.loc[left["date"].isin(dates)].reset_index(drop=True)
        right = right.loc[right["date"].isin(dates)].reset_index(drop=True)
        try:
            pd.testing.assert_frame_equal(left, right, check_dtype=False, check_like=True)
        except AssertionError as exc:
            raise ValueError(f"consistency mismatch in {table}: {exc}") from exc


def _load_settings(path: Path | None):
    from market_breadth.config import load_settings
    try:
        return load_settings(_checked_file(path or _default_config_path(), "config"))
    except ConfigurationError:
        raise
    except (OSError, TypeError, ValueError, UnicodeDecodeError) as exc:
        raise ConfigurationError("configuration is malformed") from exc


def normalize_backfill_start(anniversary: str, end_date: str, calendar: pd.DataFrame) -> str:
    parsed = pd.to_datetime(calendar["date"], errors="coerce")
    if parsed.isna().any():
        raise ValueError("calendar contains invalid dates")
    trading = pd.to_numeric(calendar["is_trading_day"], errors="coerce").eq(1) if "is_trading_day" in calendar else pd.Series(True, index=calendar.index)
    candidates = parsed.loc[trading & parsed.dt.strftime("%Y-%m-%d").le(anniversary) & parsed.dt.strftime("%Y-%m-%d").lt(end_date)]
    if candidates.empty:
        raise ValueError("calendar has no completed trading day on or before anniversary")
    return candidates.max().strftime("%Y-%m-%d")


def _scan_args(args, gateway, settings):
    from market_breadth.pipeline.backfill import run_backfill
    from market_breadth.pipeline.daily import run_daily

    universes = _universe_tuple(args.universes)
    output = _checked_directory(args.output_dir, "output") if args.output_dir else None
    if args.command == "backfill":
        end = args.end_date or resolve_completed_trading_date(gateway)
        anniversary = (pd.Timestamp(end) - pd.DateOffset(years=3)).strftime("%Y-%m-%d")
        requested_start = args.start_date or anniversary
        # Include a short lookback so a weekend/holiday anniversary can be
        # normalized to the preceding completed trading day.
        calendar_start = requested_start
        if args.start_date is None:
            calendar_start = (pd.Timestamp(anniversary) - pd.Timedelta(days=14)).strftime("%Y-%m-%d")
        calendar = gateway.trade_calendar(calendar_start, end)
        start = args.start_date or normalize_backfill_start(anniversary, end, calendar)
        validate_requested_range(start, end, calendar)
        result = run_backfill(
            gateway, replace(settings, percentile_window=args.percentile_window), start, end, output,
            universes=universes,
        )
    else:
        date = args.date or resolve_completed_trading_date(gateway)
        calendar = gateway.trade_calendar(date, date)
        validate_requested_range(date, date, calendar)
        result = run_daily(
            gateway, settings, date, output, recompute_start_date=args.recompute_start_date,
            revision_reason=args.revision_reason, universes=universes,
        )
    if output is not None:
        from market_breadth.storage.publisher import publish_result
        publish_result(result, output, output_mode=args.output_mode)
    return result


def main_scan(argv: Sequence[str] | None = None) -> int:
    try:
        args = build_scan_parser().parse_args(argv)
        from market_breadth.data_adapter.panda import PandaDataGateway
        _scan_args(args, PandaDataGateway.from_environment(), _load_settings(args.config))
        return EXIT_SUCCESS
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_OPERATIONAL
    except (argparse.ArgumentError, ValueError, DataContractError, InsufficientCoverageError) as exc:
        print(f"validation error: {exc}")
        return EXIT_VALIDATION
    except (AuthenticationError, ConfigurationError, PublicationError, ServiceError, PandaDataError, OSError, RuntimeError) as exc:
        print(f"operational error: {exc}")
        return EXIT_OPERATIONAL


def main_validate(argv: Sequence[str] | None = None) -> int:
    try:
        args = build_validate_parser().parse_args(argv)
        _load_settings(args.config)
        if args.offline:
            from market_breadth.validation import run_offline_validation
            checks = run_offline_validation(args.output, config_only=args.config_only)
            print("offline validation: PASS")
            for check in checks:
                print(f"  {check.name}: {check.message}")
        elif args.consistency is not None:
            validate_consistency(args.consistency, args.daily_output, latest_days=args.latest_days)
        elif args.prepare_manual_sample is not None:
            prepare_manual_sample(args.prepare_manual_sample, sample_size=args.sample_size, seed=args.seed)
        elif args.manual_sample is not None:
            from market_breadth.validation import validate_manual_sample as validate_reported_manual_sample
            validate_reported_manual_sample(args.manual_sample)
        elif args.output is not None or args.daily_output is not None:
            validate_offline_output(args.output or args.daily_output)
        if args.online:
            from market_breadth.validation import validate_online
            validate_online()
        return EXIT_SUCCESS
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_OPERATIONAL
    except (ValueError, ValidationError, DataContractError, jsonschema.ValidationError, OSError, UnicodeDecodeError) as exc:
        print(f"validation error: {exc}")
        return EXIT_VALIDATION
    except (AuthenticationError, ConfigurationError, ServiceError, PandaDataError, RuntimeError) as exc:
        print(f"operational error: {exc}")
        return EXIT_OPERATIONAL


__all__ = [
    "EXIT_OPERATIONAL", "EXIT_SUCCESS", "EXIT_VALIDATION", "OUTPUT_MODES", "UNIVERSES",
    "MANUAL_SAMPLE_COLUMNS", "prepare_manual_sample", "validate_consistency", "validate_manual_sample",
    "build_scan_parser", "build_validate_parser", "iso_date", "main_scan", "main_validate",
    "parse_universes", "normalize_backfill_start", "resolve_completed_trading_date",
    "validate_offline_output", "validate_requested_range",
]
