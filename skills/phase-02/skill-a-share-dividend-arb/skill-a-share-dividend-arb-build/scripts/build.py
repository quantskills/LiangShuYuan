"""Build, validate, backtest and atomically publish the production dataset."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
DEV_DIR = SCRIPT_DIR.parent
DEFAULT_PRODUCTION_DIR = DEV_DIR.parent / "skill-a-share-dividend-arb-production"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from backtest import (  # noqa: E402
    METHOD_FORWARD_START,
    METHOD_REVISION_CUTOFF,
    render_markdown_report,
    run_full_analysis,
    write_research_artifacts,
)
from core import (  # noqa: E402
    BENCHMARK_SYMBOL,
    DEFAULT_ANNOUNCEMENT_START,
    DEFAULT_HOLDING_DAYS,
    DEFAULT_LIQUIDITY_RMB,
    DEFAULT_RESEARCH_START,
    DEFAULT_SELECTION_THRESHOLD,
    MAX_HOLDING_DAYS,
    SCHEMA_VERSION,
    CostConfig,
    DividendArbError,
    PandadataClient,
    apply_default_thresholds,
    build_benchmark_table,
    canonical_json,
    construct_event_database,
    normalize_date,
    prepare_cash_dividends,
    sha256_file,
    trading_days,
)
from validate import (  # noqa: E402
    validate_artifacts,
    validate_benchmark_frame,
    validate_event_frame,
    validate_metrics,
    write_parquet_verified,
)
from research import ResearchAggregationConfig  # noqa: E402


def _log(message: str) -> None:
    print(f"[build] {message}", flush=True)


def _resolve_as_of(value: str, calendar: pd.DataFrame) -> str:
    if value.lower() != "latest":
        requested = normalize_date(value, allow_none=False)
        available = [day for day in trading_days(calendar) if day <= requested]
    else:
        today = pd.Timestamp.now(tz="Asia/Shanghai").strftime("%Y%m%d")
        available = [day for day in trading_days(calendar) if day <= today]
    if not available:
        raise DividendArbError("trade calendar contains no usable as-of date")
    return max(available)


def _future_calendar_end(as_of_hint: str | None = None) -> str:
    base = pd.Timestamp(
        normalize_date(as_of_hint, allow_none=False)
        if as_of_hint and as_of_hint.lower() != "latest"
        else pd.Timestamp.now(tz="Asia/Shanghai").strftime("%Y%m%d")
    )
    return (base + pd.Timedelta(days=450)).strftime("%Y%m%d")


def _default_costs(args: argparse.Namespace) -> CostConfig:
    return CostConfig(
        commission_buy=args.commission_buy,
        commission_sell=args.commission_sell,
        slippage_buy=args.slippage_buy,
        slippage_sell=args.slippage_sell,
        stamp_tax_before_20230828=args.stamp_tax_before,
        stamp_tax_from_20230828=args.stamp_tax_after,
        dividend_tax_short=args.dividend_tax_short,
        dividend_tax_medium=args.dividend_tax_medium,
        dividend_tax_long=args.dividend_tax_long,
    )


def _write_text(path: Path, text: str) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return {
        "path": path.name,
        "size_bytes": int(path.stat().st_size),
        "sha256": sha256_file(path),
    }


def _file_meta(path: Path, *, relative: str, rows: int | None = None) -> dict[str, Any]:
    if not path.is_file():
        raise DividendArbError(f"artifact was not written: {path}")
    metadata: dict[str, Any] = {
        "path": relative,
        "size_bytes": int(path.stat().st_size),
        "sha256": sha256_file(path),
    }
    if rows is not None:
        metadata["rows"] = int(rows)
    return metadata


def _package_size_bytes(
    root: Path, *, exclude_artifacts: bool = False
) -> int:
    excluded = {".git", "__pycache__", ".cache"}
    artifact_paths = {
        Path("database.parquet"),
        Path("benchmark.parquet"),
        Path("manifest.json"),
        Path("reports") / "metrics.json",
        Path("reports") / "backtest_report.md",
        Path("reports") / "research_daily.parquet",
        Path("reports") / "research_constituents.parquet",
        Path("reports") / "research_aggregation.svg",
        Path("reports") / "portfolio_daily.parquet",
        Path("reports") / "portfolio_holdings.parquet",
        Path("reports") / "portfolio_trades.parquet",
        Path("reports") / "portfolio_backtest.svg",
    }
    total = 0
    for path in root.rglob("*"):
        if not path.is_file() or any(part in excluded for part in path.parts):
            continue
        if exclude_artifacts and path.relative_to(root) in artifact_paths:
            continue
        total += path.stat().st_size
    return total


def _publish_with_rollback(stage: Path, production: Path) -> None:
    """Replace a complete snapshot and retire legacy files transactionally.

    The manifest is replaced last. Existing targets and legacy portfolio
    artifacts are moved into a same-filesystem backup before publication is
    committed. Any failure restores both the replaced snapshot and every
    retired legacy file while the publication lock keeps readers fail-closed.
    """

    relative_files = (
        Path("database.parquet"),
        Path("benchmark.parquet"),
        Path("reports") / "metrics.json",
        Path("reports") / "backtest_report.md",
        Path("reports") / "research_daily.parquet",
        Path("reports") / "research_constituents.parquet",
        Path("reports") / "research_aggregation.svg",
        Path("manifest.json"),
    )
    obsolete_files = (
        Path("reports") / "portfolio_daily.parquet",
        Path("reports") / "portfolio_holdings.parquet",
        Path("reports") / "portfolio_trades.parquet",
        Path("reports") / "portfolio_backtest.svg",
    )
    production.mkdir(parents=True, exist_ok=True)
    lock_path = production / ".publishing"
    try:
        with lock_path.open("x", encoding="utf-8") as handle:
            handle.write("publication in progress; readers must fail closed\n")
    except FileExistsError as exc:
        raise DividendArbError(
            f"publication lock already exists; inspect and remove only if stale: {lock_path}"
        ) from exc
    backup_root: Path | None = None
    replaced: list[Path] = []
    retired: list[Path] = []
    existed: set[Path] = set()
    directory_consistent = False
    try:
        backup_root = Path(
            tempfile.mkdtemp(
                prefix=".dividend-arb-backup-", dir=str(production.parent)
            )
        )
        for relative in relative_files:
            source = stage / relative
            if not source.is_file():
                raise DividendArbError(f"staged artifact missing: {relative}")
            target = production / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            backup = backup_root / relative
            if target.exists():
                existed.add(relative)
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup)
            os.replace(source, target)
            replaced.append(relative)
        for relative in obsolete_files:
            target = production / relative
            if not target.exists():
                continue
            backup = backup_root / relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            os.replace(target, backup)
            retired.append(relative)
        directory_consistent = True
    except BaseException as publish_error:
        rollback_errors: list[str] = []
        for relative in reversed(retired):
            target = production / relative
            backup = backup_root / relative if backup_root is not None else None
            try:
                if backup is None or not backup.exists():
                    raise OSError(f"backup missing for retired file {relative}")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(backup, target)
            except BaseException as rollback_error:
                rollback_errors.append(f"{relative}: {rollback_error}")
        for relative in reversed(replaced):
            target = production / relative
            backup = backup_root / relative if backup_root is not None else None
            try:
                if relative in existed:
                    if backup is None or not backup.exists():
                        raise OSError(f"backup missing for {relative}")
                    os.replace(backup, target)
                elif target.exists():
                    target.unlink()
            except BaseException as rollback_error:
                rollback_errors.append(f"{relative}: {rollback_error}")
        directory_consistent = not rollback_errors
        if rollback_errors:
            retained = str(backup_root) if backup_root is not None else "unavailable"
            raise DividendArbError(
                "publication failed and rollback is incomplete; the publication "
                f"lock was retained and backup is at {retained}. Recovery errors: "
                + "; ".join(rollback_errors)
            ) from publish_error
        raise
    finally:
        if directory_consistent:
            if backup_root is not None:
                shutil.rmtree(backup_root, ignore_errors=True)
            lock_path.unlink(missing_ok=True)


def _offline_query_smoke(production: Path, stage: Path, python: str) -> None:
    query = production / "scripts" / "query.py"
    if not query.is_file():
        raise DividendArbError(f"production query script missing: {query}")
    commands = [
        [
            python,
            str(query),
            "--data-dir",
            str(stage),
            "opportunities",
            "--as-of-date",
            "latest",
            "--lookahead-days",
            "10",
            "--mode",
            "both",
        ],
        [
            python,
            str(query),
            "--data-dir",
            str(stage),
            "stats",
            "--mode",
            "pre",
            "--holding-days",
            "5",
            "--start-date",
            "20250101",
        ],
        [
            python,
            str(query),
            "--data-dir",
            str(stage),
            "research",
            "--mode",
            "post",
            "--holding-days",
            "7",
            "--min-yield",
            "0.02",
        ],
        [
            python,
            str(query),
            "--data-dir",
            str(stage),
            "constituents",
            "--mode",
            "both",
            "--date",
            "latest",
        ],
    ]
    for command in commands:
        completed = subprocess.run(
            command,
            cwd=str(production),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
            check=False,
            env={
                **os.environ,
                "HTTP_PROXY": "http://127.0.0.1:9",
                "HTTPS_PROXY": "http://127.0.0.1:9",
                "ALL_PROXY": "http://127.0.0.1:9",
                "NO_PROXY": "",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
            },
        )
        if completed.returncode != 0:
            raise DividendArbError(
                f"offline query smoke failed ({' '.join(command[3:])}): "
                f"{completed.stderr.strip() or completed.stdout.strip()}"
            )
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise DividendArbError("query smoke did not emit valid JSON") from exc
        expected = {
            "metadata",
            "assumptions",
            "opportunities",
            "historical_event_stats",
            "calendar_time_research",
            "warnings",
        }
        if set(payload) != expected:
            raise DividendArbError(
                f"query JSON keys mismatch: {sorted(payload)} != {sorted(expected)}"
            )


def refresh(args: argparse.Namespace) -> dict[str, Any]:
    costs = _default_costs(args)
    costs.validate()
    production = args.production_dir.resolve()
    if production == DEV_DIR.resolve():
        raise DividendArbError("production directory must differ from development skill")
    _log("authenticating with Pandadata via environment variables")
    client = PandadataClient(retries=args.retries, retry_wait=args.retry_wait)

    calendar_start = min(args.announcement_start, "20191201")
    calendar_end = args.calendar_end or _future_calendar_end(args.as_of_date)
    _log(f"fetching SH trading calendar {calendar_start}..{calendar_end}")
    calendar = client.trade_calendar(calendar_start, calendar_end)
    as_of = _resolve_as_of(args.as_of_date, calendar)
    _log(f"resolved data_as_of={as_of}")

    _log(
        f"fetching cash-dividend and dividend-type announcements "
        f"{args.announcement_start}..{as_of}"
    )
    cash_raw = client.cash_dividends(args.announcement_start, as_of)
    dividend_raw = client.dividend_types(args.announcement_start, as_of)
    if cash_raw.empty or dividend_raw.empty:
        raise DividendArbError("Pandadata returned empty dividend data")
    cash = prepare_cash_dividends(cash_raw)
    relevant = cash.loc[cash["ex_date"].fillna("").ge(args.research_start)]
    symbols = sorted(relevant["ts_code"].dropna().astype(str).unique().tolist())
    if args.symbols:
        requested = {symbol.upper() for symbol in args.symbols}
        symbols = [symbol for symbol in symbols if symbol in requested]
        cash_raw = cash_raw.loc[
            cash_raw["symbol"].astype(str).str.upper().isin(requested)
        ].copy()
        dividend_raw = dividend_raw.loc[
            dividend_raw["symbol"].astype(str).str.upper().isin(requested)
        ].copy()
    if not symbols:
        raise DividendArbError("no event symbols found")
    _log(f"fetching raw stock daily data for {len(symbols):,} symbols")
    market_start = (
        pd.Timestamp(args.research_start) - pd.Timedelta(days=75)
    ).strftime("%Y%m%d")
    daily_raw = client.stock_daily(
        symbols,
        market_start,
        as_of,
        batch_size=args.batch_size,
    )
    if daily_raw.empty:
        raise DividendArbError("Pandadata returned empty stock daily data")

    _log(f"fetching {BENCHMARK_SYMBOL} daily benchmark")
    index_raw = client.index_daily(BENCHMARK_SYMBOL, args.research_start, as_of)
    if index_raw.empty:
        raise DividendArbError("Pandadata returned empty benchmark data")
    benchmark = build_benchmark_table(calendar, index_raw, symbol=BENCHMARK_SYMBOL)
    benchmark = benchmark.loc[
        benchmark["date"].astype(str).ge(args.research_start)
    ].reset_index(drop=True)

    _log("constructing standardized event database")
    events = construct_event_database(
        cash_raw,
        dividend_raw,
        daily_raw,
        calendar,
        as_of=as_of,
        research_start=args.research_start,
        costs=costs,
        min_liquidity=args.min_liquidity,
    )
    thresholds = {
        "pre": DEFAULT_SELECTION_THRESHOLD,
        "post": DEFAULT_SELECTION_THRESHOLD,
    }
    events = apply_default_thresholds(events, thresholds)
    event_validation = validate_event_frame(
        events,
        calendar=calendar,
        require_oos=not args.allow_small_fixture,
        require_training=True,
    )
    event_validation.require()
    benchmark_validation = validate_benchmark_frame(
        benchmark, expected_as_of=as_of
    )
    benchmark_validation.require()

    _log(
        "running independent event statistics and the auxiliary dynamic-N_t "
        "calendar-time research aggregation"
    )
    research_config = ResearchAggregationConfig()
    research_config.validate()
    research_artifact_sink: dict[str, list[pd.DataFrame]] = {}
    analysis = run_full_analysis(
        events,
        benchmark,
        holding_days=args.holding_days,
        horizons=args.horizons,
        costs=costs,
        research_config=research_config,
        artifact_sink=research_artifact_sink,
    )
    metrics_validation = validate_metrics(
        analysis, require_oos=not args.allow_small_fixture
    )
    metrics_validation.require()

    stage = Path(
        tempfile.mkdtemp(prefix=".dividend-arb-stage-", dir=str(production.parent))
    )
    try:
        _log("writing and rereading Zstandard Parquet artifacts")
        database_meta = write_parquet_verified(
            events, stage / "database.parquet", primary_key="event_id"
        )
        benchmark_meta = write_parquet_verified(
            benchmark, stage / "benchmark.parquet", primary_key="date"
        )
        metrics_meta = _write_text(
            stage / "reports" / "metrics.json",
            canonical_json(analysis) + "\n",
        )
        metrics_meta["path"] = "reports/metrics.json"
        report = render_markdown_report(
            analysis,
            data_as_of=as_of,
            row_count=len(events),
            thresholds=thresholds,
        )
        report_meta = _write_text(
            stage / "reports" / "backtest_report.md", report
        )
        report_meta["path"] = "reports/backtest_report.md"
        research_paths = write_research_artifacts(
            research_artifact_sink,
            stage / "reports",
        )
        research_file_meta: dict[str, dict[str, Any]] = {}
        for key, path in research_paths.items():
            relative = f"reports/{path.name}"
            rows = None
            if key in research_artifact_sink:
                rows = int(
                    sum(
                        len(frame)
                        for frame in research_artifact_sink.get(key, [])
                    )
                )
            research_file_meta[relative] = _file_meta(
                path,
                relative=relative,
                rows=rows,
            )
        now = pd.Timestamp.now(tz="Asia/Shanghai").isoformat()
        manifest: dict[str, Any] = {
            "skill": "skill-a-share-dividend-arb-production",
            "schema_version": SCHEMA_VERSION,
            "analysis_schema_version": "3.0.0",
            "analysis_revision": (
                "fixed_2pct_annual_summary_dynamic_nt_non_simulation"
            ),
            "build_date": now,
            "data_as_of": as_of,
            "data_range": {
                "announcement_start": args.announcement_start,
                "research_start": args.research_start,
                "research_end": as_of,
                "calendar_end": str(benchmark["date"].max()),
                "rule_period": ["20210101", "20241231"],
                "method_revision_backtest_start": "20250101",
                "method_revision_cutoff": METHOD_REVISION_CUTOFF,
                "method_revision_forward_start": METHOD_FORWARD_START,
            },
            "row_count": int(len(events)),
            "benchmark_row_count": int(len(benchmark)),
            "default_parameters": {
                "mode": "both",
                "holding_days": args.holding_days,
                "lookahead_days": 10,
                "max_holding_days": MAX_HOLDING_DAYS,
                "min_liquidity_rmb": args.min_liquidity,
                "selection_threshold": DEFAULT_SELECTION_THRESHOLD,
                "research": {
                    **asdict(research_config),
                    "daily_reconstitution": True,
                    "transaction_costs_modeled": False,
                },
                "costs": asdict(costs),
            },
            "thresholds": {
                "pre_estimated_net_yield": thresholds["pre"],
                "post_estimated_gross_yield": thresholds["post"],
                "fixed_value": DEFAULT_SELECTION_THRESHOLD,
                "basis": "rounded_historical_reference",
                "historical_reference_period": ["20210101", "20241231"],
            },
            "source": {
                "provider": "Pandadata",
                "package": "panda-data==0.0.9",
                "interfaces": [
                    "get_stock_cash_dividend",
                    "get_stock_dividend",
                    "get_stock_daily",
                    "get_trade_cal",
                    "get_index_daily",
                ],
                "benchmark_symbol": BENCHMARK_SYMBOL,
                "price_adjustment": "raw_unadjusted",
            },
            "files": {
                "database.parquet": database_meta,
                "benchmark.parquet": benchmark_meta,
                "reports/metrics.json": metrics_meta,
                "reports/backtest_report.md": report_meta,
                **research_file_meta,
            },
            "validation": {
                "events": event_validation.as_dict(),
                "benchmark": benchmark_validation.as_dict(),
                "metrics": metrics_validation.as_dict(),
            },
        }
        _write_text(stage / "manifest.json", canonical_json(manifest) + "\n")

        _log("validating the complete staged artifact set and frozen rules")
        validate_artifacts(
            database_path=stage / "database.parquet",
            benchmark_path=stage / "benchmark.parquet",
            manifest_path=stage / "manifest.json",
            metrics_path=stage / "reports" / "metrics.json",
            require_oos=not args.allow_small_fixture,
        )
        _log("running production CLI smoke tests with network disabled")
        _offline_query_smoke(production, stage, sys.executable)
        stage_size = _package_size_bytes(stage)
        existing_non_artifact = (
            _package_size_bytes(production, exclude_artifacts=True)
            if production.exists()
            else 0
        )
        package_limit = 50 * 1024 * 1024
        if stage_size + existing_non_artifact > package_limit:
            raise DividendArbError(
                f"estimated production package exceeds 50MB: "
                f"{stage_size + existing_non_artifact:,} bytes"
            )
        _log("all checks passed; atomically replacing production artifacts")
        _publish_with_rollback(stage, production)
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    return {
        "published": True,
        "production_dir": str(production),
        "data_as_of": as_of,
        "event_rows": int(len(events)),
        "benchmark_rows": int(len(benchmark)),
        "thresholds": thresholds,
        "package_size_bytes": _package_size_bytes(production),
    }


def rebacktest(args: argparse.Namespace) -> dict[str, Any]:
    """Atomically republish analysis artifacts from the verified local snapshot."""

    production = args.production_dir.resolve()
    database_path = production / "database.parquet"
    benchmark_path = production / "benchmark.parquet"
    manifest_path = production / "manifest.json"
    for path in (database_path, benchmark_path, manifest_path):
        if not path.is_file():
            raise DividendArbError(f"existing production artifact missing: {path}")
    with manifest_path.open("r", encoding="utf-8") as handle:
        previous_manifest = json.load(handle)
    defaults = previous_manifest.get("default_parameters", {})
    cost_values = defaults.get("costs", {})
    if not isinstance(cost_values, Mapping):
        raise DividendArbError("manifest default cost assumptions are invalid")
    costs = CostConfig(**dict(cost_values))
    costs.validate()
    research_config = ResearchAggregationConfig()
    research_config.validate()
    holding_days = int(
        args.holding_days
        if args.holding_days is not None
        else defaults.get("holding_days", DEFAULT_HOLDING_DAYS)
    )
    horizons = (
        [int(value) for value in args.horizons]
        if args.horizons
        else [1, 5, 10, 20]
    )

    _log("loading and validating the existing real-data production snapshot")
    events = pd.read_parquet(database_path, engine="pyarrow")
    benchmark = pd.read_parquet(benchmark_path, engine="pyarrow")
    fixed_thresholds = {
        "pre": DEFAULT_SELECTION_THRESHOLD,
        "post": DEFAULT_SELECTION_THRESHOLD,
    }
    events = apply_default_thresholds(events, fixed_thresholds)
    event_validation = validate_event_frame(
        events,
        calendar=benchmark,
        require_oos=True,
        require_training=True,
    )
    event_validation.require()
    data_as_of = str(previous_manifest.get("data_as_of") or events["data_as_of"].max())
    benchmark_validation = validate_benchmark_frame(
        benchmark,
        expected_as_of=data_as_of,
    )
    benchmark_validation.require()

    _log(
        "recomputing independent event statistics and the auxiliary dynamic-N_t "
        "calendar-time research aggregation without network access"
    )
    sink: dict[str, list[pd.DataFrame]] = {}
    analysis = run_full_analysis(
        events,
        benchmark,
        holding_days=holding_days,
        horizons=horizons,
        costs=costs,
        research_config=research_config,
        artifact_sink=sink,
    )
    metrics_validation = validate_metrics(analysis, require_oos=True)
    metrics_validation.require()

    stage = Path(
        tempfile.mkdtemp(prefix=".dividend-arb-stage-", dir=str(production.parent))
    )
    try:
        database_meta = write_parquet_verified(
            events,
            stage / "database.parquet",
            primary_key="event_id",
        )
        benchmark_meta = write_parquet_verified(
            benchmark,
            stage / "benchmark.parquet",
            primary_key="date",
        )
        metrics_meta = _write_text(
            stage / "reports" / "metrics.json",
            canonical_json(analysis) + "\n",
        )
        metrics_meta["path"] = "reports/metrics.json"
        report_meta = _write_text(
            stage / "reports" / "backtest_report.md",
            render_markdown_report(
                analysis,
                data_as_of=data_as_of,
                row_count=len(events),
                thresholds=fixed_thresholds,
            ),
        )
        report_meta["path"] = "reports/backtest_report.md"
        research_paths = write_research_artifacts(
            sink,
            stage / "reports",
        )
        research_file_meta: dict[str, dict[str, Any]] = {}
        for key, path in research_paths.items():
            relative = f"reports/{path.name}"
            rows = (
                int(sum(len(frame) for frame in sink.get(key, [])))
                if key in sink
                else None
            )
            research_file_meta[relative] = _file_meta(
                path,
                relative=relative,
                rows=rows,
            )

        manifest = json.loads(json.dumps(previous_manifest))
        manifest["build_date"] = pd.Timestamp.now(tz="Asia/Shanghai").isoformat()
        manifest["analysis_schema_version"] = "3.0.0"
        manifest["analysis_revision"] = (
            "fixed_2pct_annual_summary_dynamic_nt_non_simulation"
        )
        manifest.setdefault("data_range", {})
        manifest["data_range"].pop("out_of_sample_start", None)
        manifest["data_range"]["method_revision_backtest_start"] = "20250101"
        manifest["data_range"]["method_revision_cutoff"] = METHOD_REVISION_CUTOFF
        manifest["data_range"]["method_revision_forward_start"] = METHOD_FORWARD_START
        manifest.setdefault("default_parameters", {})
        manifest["default_parameters"].pop("portfolio", None)
        manifest["default_parameters"].pop("selection_quantile", None)
        manifest["default_parameters"].update(
            {
                "holding_days": holding_days,
                "selection_threshold": DEFAULT_SELECTION_THRESHOLD,
                "research": {
                    **asdict(research_config),
                    "daily_reconstitution": True,
                    "transaction_costs_modeled": False,
                },
                "costs": asdict(costs),
            }
        )
        manifest["thresholds"] = {
            "pre_estimated_net_yield": DEFAULT_SELECTION_THRESHOLD,
            "post_estimated_gross_yield": DEFAULT_SELECTION_THRESHOLD,
            "fixed_value": DEFAULT_SELECTION_THRESHOLD,
            "basis": "rounded_historical_reference",
            "historical_reference_period": ["20210101", "20241231"],
        }
        manifest["files"] = {
            "database.parquet": database_meta,
            "benchmark.parquet": benchmark_meta,
            "reports/metrics.json": metrics_meta,
            "reports/backtest_report.md": report_meta,
            **research_file_meta,
        }
        manifest["validation"] = {
            "events": event_validation.as_dict(),
            "benchmark": benchmark_validation.as_dict(),
            "metrics": metrics_validation.as_dict(),
        }
        _write_text(stage / "manifest.json", canonical_json(manifest) + "\n")
        validate_artifacts(
            database_path=stage / "database.parquet",
            benchmark_path=stage / "benchmark.parquet",
            manifest_path=stage / "manifest.json",
            metrics_path=stage / "reports" / "metrics.json",
            require_oos=True,
        )
        _offline_query_smoke(production, stage, sys.executable)
        stage_size = _package_size_bytes(stage)
        existing_non_artifact = _package_size_bytes(
            production,
            exclude_artifacts=True,
        )
        if stage_size + existing_non_artifact > 50 * 1024 * 1024:
            raise DividendArbError("rebacktested production package exceeds 50MB")
        _log("all local checks passed; atomically publishing revised analysis")
        _publish_with_rollback(stage, production)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return {
        "published": True,
        "source_data_refreshed": False,
        "production_dir": str(production),
        "data_as_of": data_as_of,
        "analysis_schema_version": "3.0.0",
        "holding_days": holding_days,
        "research_config": {
            **asdict(research_config),
            "daily_reconstitution": True,
            "transaction_costs_modeled": False,
        },
        "package_size_bytes": _package_size_bytes(production),
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    refresh_parser = subparsers.add_parser("refresh", help="rebuild and publish")
    refresh_parser.add_argument(
        "--production-dir", type=Path, default=DEFAULT_PRODUCTION_DIR
    )
    refresh_parser.add_argument("--as-of-date", default="latest")
    refresh_parser.add_argument(
        "--announcement-start", default=DEFAULT_ANNOUNCEMENT_START
    )
    refresh_parser.add_argument("--research-start", default=DEFAULT_RESEARCH_START)
    refresh_parser.add_argument("--calendar-end")
    refresh_parser.add_argument("--symbols", nargs="+")
    refresh_parser.add_argument("--batch-size", type=int, default=500)
    refresh_parser.add_argument("--retries", type=int, default=3)
    refresh_parser.add_argument("--retry-wait", type=float, default=1.0)
    refresh_parser.add_argument("--min-liquidity", type=float, default=DEFAULT_LIQUIDITY_RMB)
    refresh_parser.add_argument("--holding-days", type=int, default=DEFAULT_HOLDING_DAYS)
    refresh_parser.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 10, 20])
    refresh_parser.add_argument("--commission-buy", type=float, default=0.0003)
    refresh_parser.add_argument("--commission-sell", type=float, default=0.0003)
    refresh_parser.add_argument("--slippage-buy", type=float, default=0.0005)
    refresh_parser.add_argument("--slippage-sell", type=float, default=0.0005)
    refresh_parser.add_argument("--stamp-tax-before", type=float, default=0.0010)
    refresh_parser.add_argument("--stamp-tax-after", type=float, default=0.0005)
    refresh_parser.add_argument("--dividend-tax-short", type=float, default=0.20)
    refresh_parser.add_argument("--dividend-tax-medium", type=float, default=0.10)
    refresh_parser.add_argument("--dividend-tax-long", type=float, default=0.00)
    refresh_parser.add_argument(
        "--allow-small-fixture",
        action="store_true",
        help="Testing only; never use for production publication.",
    )
    rebacktest_parser = subparsers.add_parser(
        "rebacktest",
        help="republish analysis from the existing verified local snapshot",
    )
    rebacktest_parser.add_argument(
        "--production-dir",
        type=Path,
        default=DEFAULT_PRODUCTION_DIR,
    )
    rebacktest_parser.add_argument("--holding-days", type=int)
    rebacktest_parser.add_argument("--horizons", type=int, nargs="+")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "refresh":
        print(canonical_json(refresh(args)))
        return 0
    if args.command == "rebacktest":
        print(canonical_json(rebacktest(args)))
        return 0
    raise DividendArbError(f"unknown command: {args.command}")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (DividendArbError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
