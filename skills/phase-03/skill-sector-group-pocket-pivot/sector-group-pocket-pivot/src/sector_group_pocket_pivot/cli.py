"""Command-line orchestration for scans, event studies, and validation."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd

from .config import load_config
from .data_gateway import PandaDataGateway
from .errors import GatewayError, PublicationError
from .event_study import EventStudyContext, evaluate_event
from .pipeline import _DEFAULT_BAR_HISTORY_DAYS, RangeCache, run_scan
from .publication import publish_scan, validate_publication
from .reporting import build_sector_summary, render_markdown

_ROOT = Path(__file__).parents[2]
_DEFAULT_CONFIG = _ROOT / "config" / "defaults.yml"
_DEFAULT_OUTPUT = _ROOT.parent / "sector-group-pocket-pivot-production"
_CANONICAL = (
    "calendar",
    "trade_list",
    "details",
    "status_changes",
    "memberships",
    "raw_bars",
    "adjusted_bars",
)


class FixtureGateway:
    def __init__(self, directory: Path) -> None:
        if not directory.is_dir():
            raise ValueError("--offline-fixture must be a directory")
        self.directory = directory

    def scan_inputs(self, analysis_date: str) -> dict[str, pd.DataFrame]:
        missing = [name for name in _CANONICAL if not (self.directory / f"{name}.csv").is_file()]
        if missing:
            raise ValueError(
                "offline fixture directory is missing: "
                + ", ".join(f"{name}.csv" for name in missing)
            )
        return {name: pd.read_csv(self.directory / f"{name}.csv") for name in _CANONICAL}


def _range_calendar_dates(calendar: pd.DataFrame, start: str, end: str) -> list[str]:
    column = "nature_date" if "nature_date" in calendar.columns else "date"
    if column not in calendar.columns:
        raise ValueError("calendar must contain nature_date or date")
    dates = pd.to_datetime(calendar[column], format="%Y%m%d", errors="coerce")
    if dates.isna().any():
        raise ValueError("calendar contains invalid dates")
    if "is_trade" in calendar.columns:
        flags = pd.to_numeric(calendar["is_trade"], errors="coerce").fillna(0).astype(bool)
        dates = dates[flags.to_numpy()]
    start_date = pd.Timestamp(start)
    end_date = pd.Timestamp(end)
    return [
        value.strftime("%Y%m%d")
        for value in dates.sort_values().drop_duplicates()
        if start_date <= value <= end_date
    ]


def _date_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if bool(args.date) == bool(args.start_date or args.end_date):
        parser.error("provide either --date or both --start-date and --end-date")
    if bool(args.start_date) != bool(args.end_date):
        parser.error("--start-date requires --end-date and vice versa")
    if args.start_date and args.end_date and args.start_date > args.end_date:
        parser.error("--start-date must not be later than --end-date")


def _date(value: str) -> str:
    parsed = pd.to_datetime(value, format="%Y%m%d", errors="coerce")
    if pd.isna(parsed):
        raise argparse.ArgumentTypeError("date must be YYYYMMDD")
    return pd.Timestamp(parsed).strftime("%Y%m%d")


def _scan_parser(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("scan")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--date", type=_date)
    group.add_argument("--start-date", type=_date)
    parser.add_argument("--end-date", type=_date)
    parser.add_argument("--industry")
    parser.add_argument("--config", type=Path, default=_DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=_DEFAULT_OUTPUT)
    parser.add_argument("--offline-fixture", type=Path)
    parser.add_argument("--online", action="store_true")
    return parser


def _scan(args: argparse.Namespace) -> int:
    _date_args(_scan_parser_for_error, args)
    config = load_config(args.config)
    if args.offline_fixture is not None and args.online:
        raise ValueError("--offline-fixture and --online are mutually exclusive")
    if args.offline_fixture is not None:
        gateway: Any = FixtureGateway(args.offline_fixture)
    elif args.online:
        gateway = PandaDataGateway.from_environment()
    else:
        raise GatewayError("choose --offline-fixture or explicit --online")
    if args.date:
        dates = [args.date]
    elif isinstance(gateway, FixtureGateway):
        inputs = gateway.scan_inputs(args.end_date)
        dates = _range_calendar_dates(inputs["calendar"], args.start_date, args.end_date)
    else:
        dates = _range_calendar_dates(
            pd.DataFrame(gateway.trade_calendar(args.start_date, args.end_date)),
            args.start_date,
            args.end_date,
        )
    if not dates:
        raise ValueError("date range contains no fixture trading dates")
    # 多日在线扫描：一次性拉取全量数据，后续按日期切片复用
    if len(dates) > 1 and not isinstance(gateway, FixtureGateway):
        first_point = pd.Timestamp(dates[0])
        last_point = pd.Timestamp(dates[-1])
        history_start = (first_point - pd.Timedelta(days=_DEFAULT_BAR_HISTORY_DAYS)).strftime("%Y%m%d")
        range_end = last_point.strftime("%Y%m%d")

        calendar_full = pd.DataFrame(gateway.trade_calendar(history_start, range_end))
        trade_list_frames = [pd.DataFrame(gateway.trade_list(d)) for d in dates]
        trade_list_full = pd.concat(trade_list_frames, ignore_index=True)
        symbol_col = "symbol" if "symbol" in trade_list_full.columns else "stock_symbol"
        symbols_all = sorted(
            trade_list_full[symbol_col].dropna().astype(str).unique().tolist()
        )
        details_full = pd.DataFrame(gateway.stock_detail(symbols_all))
        statuses_full = pd.DataFrame(
            gateway.status_changes(symbols_all, history_start, range_end)
        )
        memberships_full = pd.DataFrame(gateway.industry_constituents(level="L2"))
        raw_full, adjusted_full = gateway.stock_bars(symbols_all, history_start, range_end)

        gateway = RangeCache(
            calendar=calendar_full,
            trade_list=trade_list_full,
            details=details_full,
            status_changes=statuses_full,
            memberships=memberships_full,
            raw_bars=pd.DataFrame(raw_full),
            adjusted_bars=pd.DataFrame(adjusted_full),
        )
    # Build symbol→name lookup from details (used to enrich stock_signals)
    _details_df: pd.DataFrame | None = None
    if hasattr(gateway, "details") and isinstance(gateway.details, pd.DataFrame):
        _details_df = gateway.details
    elif hasattr(gateway, "scan_inputs"):
        try:
            _details_df = pd.DataFrame(gateway.scan_inputs(dates[0]).get("details", []))
        except Exception:  # noqa: BLE001 - optional name enrichment must not abort a scan.
            _details_df = None
    _symbol_name: dict[str, str] = {}
    if _details_df is not None and "name" in _details_df.columns:
        sym_col = "symbol" if "symbol" in _details_df.columns else "stock_symbol"
        if sym_col in _details_df.columns:
            _symbol_name = dict(
                zip(_details_df[sym_col].astype(str), _details_df["name"].astype(str))
            )

    for analysis_date in dates:
        result = run_scan(analysis_date, gateway=gateway, config=config)
        if args.industry:
            result = replace(
                result,
                sectors=tuple(
                    item for item in result.sectors if item.industry_code == args.industry
                ),
            )
        # Collect strict-pivot symbols per sector for report enrichment
        strict_by_sector: dict[str, list[dict[str, str]]] = {}
        memberships_df = (
            gateway.memberships if hasattr(gateway, "memberships") and isinstance(gateway.memberships, pd.DataFrame)
            else pd.DataFrame()
        )
        if not memberships_df.empty:
            sym_col = "stock_symbol" if "stock_symbol" in memberships_df.columns else "symbol"
            code_col = "l2_code" if "l2_code" in memberships_df.columns else None
            if sym_col in memberships_df.columns and code_col:
                sym_to_sector = dict(zip(memberships_df[sym_col].astype(str), memberships_df[code_col].astype(str)))
                for p in result.pivots:
                    if p.is_strict:
                        code = sym_to_sector.get(p.symbol, "")
                        if code:
                            strict_by_sector.setdefault(code, []).append({
                                "symbol": p.symbol,
                                "name": _symbol_name.get(p.symbol, ""),
                            })
        summary = build_sector_summary(result, strict_by_sector=strict_by_sector)
        artifacts: dict[str, bytes] = {
            "sector_summary.json": json.dumps(
                summary, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
            ).encode("utf-8"),
            "report.md": render_markdown(summary).encode("utf-8"),
            "quality.json": json.dumps(
                result.quality_metrics, sort_keys=True, allow_nan=False
            ).encode("utf-8"),
            "stock_signals.parquet": _parquet_bytes(
                pd.DataFrame(
                    [
                        {
                            "symbol": p.symbol,
                            "name": _symbol_name.get(p.symbol, ""),
                            "analysis_date": p.analysis_date,
                            "is_strict": p.is_strict,
                        }
                        for p in result.pivots
                    ]
                )
            ),
            "sector_daily.parquet": _parquet_bytes(
                pd.DataFrame(
                    [
                        {
                            "industry_code": s.industry_code,
                            "analysis_date": s.analysis_date,
                            "state": s.state.value,
                            "signals": s.signals,
                        }
                        for s in result.sectors
                    ]
                )
            ),
        }
        digest = hashlib.sha256(args.config.read_bytes()).hexdigest()
        metadata = {
            "analysis_date": result.analysis_date,
            "rule_version": result.rule_version,
            "data_version": result.data_version,
            "configuration_digest": digest,
        }
        publish_scan(
            artifacts,
            args.output,
            metadata=metadata,
            archive_name=result.analysis_date,
        )
    print(f"published scan for {dates[-1]} to {args.output / 'latest'}")
    return 0


def _parquet_bytes(frame: pd.DataFrame) -> bytes:
    import io

    stream = io.BytesIO()
    frame.to_parquet(stream, index=False)
    return stream.getvalue()


def _event_study(args: argparse.Namespace) -> int:
    _date_args(_event_parser_for_error, args)
    if args.offline and args.online:
        raise ValueError("--offline and --online are mutually exclusive")
    if args.offline_fixture is not None and args.online:
        raise ValueError("--offline-fixture and --online are mutually exclusive")
    if args.offline_fixture is None:
        if not args.online:
            raise GatewayError("choose --offline or explicit --online")
        raise GatewayError("online event-study adapter is not available")
    if not args.offline and not args.online:
        args.offline = True
    if not args.offline_fixture.is_dir():
        raise ValueError("--offline-fixture must be a directory")
    source = args.offline_fixture / "event_study.json"
    if not source.is_file():
        raise ValueError("offline fixture directory is missing event_study.json")
    payload = json.loads(source.read_text(encoding="utf-8"))
    event_date = payload.get("event_date") or args.date or args.start_date
    if event_date is None:
        raise ValueError("event-study fixture must contain event_date")
    start = args.start_date
    end = args.end_date

    def within_range(prices: Any) -> Any:
        if start is None or end is None:
            return prices
        if isinstance(prices, pd.DataFrame):
            dates = pd.to_datetime(prices["date"], errors="coerce")
            return prices.loc[dates.between(pd.Timestamp(start), pd.Timestamp(end))].copy()
        return {
            symbol: {
                date: value
                for date, value in series.items()
                if start <= pd.Timestamp(date).strftime("%Y%m%d") <= end
            }
            for symbol, series in prices.items()
        }

    result = evaluate_event(
        EventStudyContext(
            event_date=event_date,
            event_members=tuple(payload["event_members"]),
            prices=within_range(payload["prices"]),
            all_a_prices=within_range(payload.get("all_a_prices"))
            if payload.get("all_a_prices") is not None
            else None,
        )
    )
    print(
        json.dumps(
            result.__dict__,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
            default=lambda value: {str(k): v for k, v in value.items()},
        )
    )
    return 0


def _validate(args: argparse.Namespace) -> int:
    if args.offline and args.output is None:
        from .validation import main as validate_offline

        return validate_offline()
    if not args.offline and not args.online:
        raise ValueError("choose --offline or --online")
    if args.output is not None:
        validate_publication(args.output)
    elif args.online:
        PandaDataGateway.from_environment()
    print("PASS validation")
    return 0


_scan_parser_for_error = argparse.ArgumentParser(add_help=False)
_event_parser_for_error = argparse.ArgumentParser(add_help=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sector-pocket-pivot")
    subparsers = parser.add_subparsers(dest="command", required=True)
    _scan_parser(subparsers)
    event_parser = subparsers.add_parser("event-study")
    event_group = event_parser.add_mutually_exclusive_group()
    event_group.add_argument("--date", type=_date)
    event_group.add_argument("--start-date", type=_date)
    event_parser.add_argument("--end-date", type=_date)
    event_mode = event_parser.add_mutually_exclusive_group()
    event_mode.add_argument("--offline", action="store_true")
    event_mode.add_argument("--online", action="store_true")
    event_parser.add_argument("--offline-fixture", type=Path)
    validate_parser = subparsers.add_parser("validate")
    validate_parser.add_argument("--offline", action="store_true")
    validate_parser.add_argument("--online", action="store_true")
    validate_parser.add_argument("--output", type=Path)
    try:
        args = parser.parse_args(argv)
        if args.command == "scan":
            return _scan(args)
        if args.command == "event-study":
            return _event_study(args)
        return _validate(args)
    except (ValueError, GatewayError, PublicationError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
