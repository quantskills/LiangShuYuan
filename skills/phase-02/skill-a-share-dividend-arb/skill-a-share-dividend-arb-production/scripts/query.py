"""Offline, read-only query CLI for the A-share dividend event dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from dataclasses import asdict, dataclass
from datetime import date as calendar_date
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


PACKAGE_DIR = Path(__file__).resolve().parent.parent
MAX_HOLDING_DAYS = 20
SNAPSHOT_READ_ATTEMPTS = 3
TRAIN_START = "20210101"
TRAIN_END = "20241231"
OOS_START = "20250101"
METHOD_REVISION_CUTOFF = "20260724"
METHOD_FORWARD_START = "20260727"
TOP_LEVEL_KEYS = (
    "metadata",
    "assumptions",
    "opportunities",
    "historical_event_stats",
    "calendar_time_research",
    "warnings",
)
ANALYSIS_SCHEMA_VERSION = "3.0.0"
RESEARCH_MAX_EVENT_WEIGHT = 0.05
RESEARCH_DISPLAY_DISCLAIMER = (
    "该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的"
    "大致情况，仅供参考，非可执行仿真回测。"
)
COST_OVERRIDE_ARGUMENTS = (
    "commission_bps",
    "buy_commission_bps",
    "sell_commission_bps",
    "slippage_bps",
    "buy_slippage_bps",
    "sell_slippage_bps",
    "stamp_duty_bps",
    "dividend_tax_rate",
)


class QueryDataError(RuntimeError):
    """Local artifact, schema or point-in-time contract failure."""


class SnapshotChanged(QueryDataError):
    """The on-disk publication changed while a snapshot was being loaded."""


@dataclass(frozen=True)
class Costs:
    commission_buy: float = 0.0003
    commission_sell: float = 0.0003
    slippage_buy: float = 0.0005
    slippage_sell: float = 0.0005
    stamp_before_20230828: float = 0.0010
    stamp_from_20230828: float = 0.0005
    dividend_tax_short: float = 0.20
    dividend_tax_medium: float = 0.10
    dividend_tax_long: float = 0.00
    stamp_override: float | None = None
    dividend_tax_override: float | None = None

    def validate(self) -> None:
        for name, value in asdict(self).items():
            if value is None:
                continue
            if not math.isfinite(float(value)) or not 0 <= float(value) < 1:
                raise QueryDataError(f"invalid rate {name}={value!r}")


@dataclass(frozen=True)
class Bundle:
    events: pd.DataFrame
    benchmark: pd.DataFrame
    manifest: Mapping[str, Any]
    data_dir: Path


def normalize_date(value: Any, *, allow_none: bool = True) -> str | None:
    if value is None or value is pd.NaT:
        if allow_none:
            return None
        raise QueryDataError("date is required")
    try:
        if pd.isna(value):
            if allow_none:
                return None
            raise QueryDataError("date is required")
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if not text:
        if allow_none:
            return None
        raise QueryDataError("date is required")
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    if len(text) == 8 and text.isdigit():
        try:
            calendar_date(int(text[:4]), int(text[4:6]), int(text[6:8]))
        except ValueError as exc:
            raise QueryDataError(f"invalid date: {value!r}") from exc
        return text
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        raise QueryDataError(f"invalid date: {value!r}")
    return parsed.strftime("%Y%m%d")


def number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def truth(value: Any) -> bool:
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def json_safe(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return None if pd.isna(value) else pd.Timestamp(value).strftime("%Y%m%d")
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (np.floating, float)):
        result = float(value)
        return result if math.isfinite(result) else None
    if isinstance(value, np.bool_):
        return bool(value)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _verify_manifest_file(
    data_dir: Path, manifest: Mapping[str, Any], relative: str
) -> tuple[Path, str]:
    path = data_dir / relative
    if not path.is_file():
        raise QueryDataError(f"required local file missing: {relative}")
    file_map = manifest.get("files", {})
    metadata = file_map.get(relative) if isinstance(file_map, Mapping) else None
    expected = metadata.get("sha256") if isinstance(metadata, Mapping) else None
    if not expected:
        raise QueryDataError(f"manifest has no hash for {relative}")
    return path, str(expected)


def _read_manifest(path: Path) -> tuple[bytes, Mapping[str, Any]]:
    try:
        raw = path.read_bytes()
        manifest = json.loads(raw.decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise QueryDataError(f"cannot read manifest.json: {exc}") from exc
    if not isinstance(manifest, Mapping):
        raise QueryDataError("manifest.json must contain a JSON object")
    return raw, manifest


def _snapshot_changed(
    *,
    lock_path: Path,
    manifest_path: Path,
    manifest_bytes: bytes,
) -> bool:
    if lock_path.exists():
        return True
    try:
        return manifest_path.read_bytes() != manifest_bytes
    except OSError:
        return True


def _load_bundle_once(root: Path) -> Bundle:
    lock_path = root / ".publishing"
    if lock_path.exists():
        raise SnapshotChanged(
            "production publication is in progress or left a stale lock"
        )
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        if lock_path.exists():
            raise SnapshotChanged("publication started before manifest read")
        raise QueryDataError("required local file missing: manifest.json")
    try:
        manifest_bytes, manifest = _read_manifest(manifest_path)
        database_path, database_expected = _verify_manifest_file(
            root, manifest, "database.parquet"
        )
        benchmark_path, benchmark_expected = _verify_manifest_file(
            root, manifest, "benchmark.parquet"
        )
    except QueryDataError as exc:
        if lock_path.exists():
            raise SnapshotChanged(
                "publication changed during manifest/file discovery"
            ) from exc
        raise
    expected_hashes = {
        "database.parquet": database_expected,
        "benchmark.parquet": benchmark_expected,
    }
    paths = {
        "database.parquet": database_path,
        "benchmark.parquet": benchmark_path,
    }
    try:
        before_hashes = {
            relative: _sha256(path) for relative, path in paths.items()
        }
    except OSError as exc:
        if _snapshot_changed(
            lock_path=lock_path,
            manifest_path=manifest_path,
            manifest_bytes=manifest_bytes,
        ):
            raise SnapshotChanged(
                "publication changed during initial hash verification"
            ) from exc
        raise QueryDataError(f"cannot hash local artifacts: {exc}") from exc
    mismatches = [
        relative
        for relative, expected in expected_hashes.items()
        if before_hashes[relative] != expected
    ]
    if mismatches:
        if _snapshot_changed(
            lock_path=lock_path,
            manifest_path=manifest_path,
            manifest_bytes=manifest_bytes,
        ):
            raise SnapshotChanged("publication changed during manifest verification")
        raise QueryDataError(
            f"SHA-256 mismatch for {', '.join(sorted(mismatches))}"
        )
    try:
        events = pd.read_parquet(database_path, engine="pyarrow")
        benchmark = pd.read_parquet(benchmark_path, engine="pyarrow")
    except Exception as exc:
        if _snapshot_changed(
            lock_path=lock_path,
            manifest_path=manifest_path,
            manifest_bytes=manifest_bytes,
        ):
            raise SnapshotChanged("publication changed during Parquet read") from exc
        raise QueryDataError(f"cannot read local Parquet: {exc}") from exc
    try:
        after_hashes = {
            relative: _sha256(path) for relative, path in paths.items()
        }
        manifest_bytes_after = manifest_path.read_bytes()
    except OSError as exc:
        raise SnapshotChanged(
            "publication changed during post-read verification"
        ) from exc
    if (
        lock_path.exists()
        or manifest_bytes_after != manifest_bytes
        or after_hashes != before_hashes
        or any(
            after_hashes[relative] != expected
            for relative, expected in expected_hashes.items()
        )
    ):
        raise SnapshotChanged("publication changed while local artifacts were read")
    required = {
        "event_id",
        "ts_code",
        "announcement_date",
        "record_date",
        "ex_date",
        "payment_date",
        "gross_cash_per_share",
        "pre_entry_date",
        "pre_entry_open",
        "pre_entry_close",
        "post_entry_date",
        "post_entry_open",
        "post_entry_close",
        "pre_estimated_net_yield",
        "post_estimated_gross_yield",
        "pre_eligible",
        "post_eligible",
        "pre_default_rule",
        "post_default_rule",
        "event_status",
        "data_as_of",
        "schema_version",
    }
    for offset in range(MAX_HOLDING_DAYS + 1):
        suffix = f"d{offset:02d}"
        required.update(
            {
                f"path_date_{suffix}",
                f"path_open_{suffix}",
                f"path_close_{suffix}",
                f"path_tradable_{suffix}",
            }
        )
    missing = sorted(required.difference(events.columns))
    if missing:
        raise QueryDataError(f"database schema missing columns: {missing}")
    if events.empty:
        raise QueryDataError("database.parquet is empty")
    if events["event_id"].isna().any() or events["event_id"].duplicated().any():
        raise QueryDataError("database event_id is null or non-unique")
    if int(manifest.get("row_count", -1)) != len(events):
        raise QueryDataError("manifest row_count does not match database")
    schema = str(manifest.get("schema_version", ""))
    if not schema or not events["schema_version"].astype(str).eq(schema).all():
        raise QueryDataError("manifest/database schema_version mismatch")
    if not {"date", "is_trade", "symbol"}.issubset(benchmark.columns):
        raise QueryDataError("benchmark schema missing date/is_trade/symbol")
    benchmark = benchmark.copy()
    benchmark["date"] = benchmark["date"].map(normalize_date)
    benchmark = benchmark.sort_values("date").drop_duplicates("date", keep="last")
    if not {"open", "close", "pre_close"}.issubset(benchmark.columns):
        raise QueryDataError("benchmark schema missing open/close/pre_close")
    for column in ("open", "close", "pre_close"):
        benchmark[column] = pd.to_numeric(benchmark[column], errors="coerce")
    priced = benchmark["close"].notna()
    if int(priced.sum()) < 2:
        raise QueryDataError("benchmark has fewer than two priced trading days")
    last_priced = str(benchmark.loc[priced, "date"].max())
    if last_priced != normalize_date(manifest.get("data_as_of"), allow_none=False):
        raise QueryDataError("benchmark last priced date does not equal manifest data_as_of")
    historical = benchmark["date"].astype(str).le(last_priced)
    if benchmark.loc[historical, ["open", "close", "pre_close"]].isna().any(axis=None):
        raise QueryDataError("benchmark contains an interior historical price gap")
    if benchmark.loc[historical, ["open", "close", "pre_close"]].le(0).any(axis=None):
        raise QueryDataError("benchmark historical prices must be positive")
    return Bundle(events=events, benchmark=benchmark, manifest=manifest, data_dir=root)


def load_bundle(data_dir: Path) -> Bundle:
    root = data_dir.resolve()
    last_error: SnapshotChanged | None = None
    for attempt in range(SNAPSHOT_READ_ATTEMPTS):
        try:
            return _load_bundle_once(root)
        except SnapshotChanged as exc:
            last_error = exc
            if attempt + 1 < SNAPSHOT_READ_ATTEMPTS:
                time.sleep(0.05)
    raise QueryDataError(
        "could not obtain a stable local snapshot after "
        f"{SNAPSHOT_READ_ATTEMPTS} attempts: {last_error}"
    )


def _load_hashed_report_parquet(bundle: Bundle, relative: str) -> pd.DataFrame:
    """Read one optional report artifact only after manifest hash verification."""

    lock_path = bundle.data_dir / ".publishing"
    manifest_path = bundle.data_dir / "manifest.json"
    if lock_path.exists():
        raise QueryDataError("production publication is in progress")
    path, expected = _verify_manifest_file(
        bundle.data_dir, bundle.manifest, relative
    )
    try:
        before = _sha256(path)
        if before != expected:
            raise QueryDataError(f"SHA-256 mismatch for {relative}")
        frame = pd.read_parquet(path, engine="pyarrow")
        after = _sha256(path)
        _, current_manifest = _read_manifest(manifest_path)
    except QueryDataError:
        raise
    except Exception as exc:
        raise QueryDataError(f"cannot read {relative}: {exc}") from exc
    if (
        lock_path.exists()
        or before != after
        or after != expected
        or current_manifest != bundle.manifest
    ):
        raise QueryDataError(
            f"publication changed while {relative} was being read"
        )
    return frame


def _costs(args: argparse.Namespace, manifest: Mapping[str, Any]) -> Costs:
    defaults = manifest.get("default_parameters", {})
    base = defaults.get("costs", {}) if isinstance(defaults, Mapping) else {}
    if not isinstance(base, Mapping):
        raise QueryDataError("manifest default_parameters.costs must be an object")

    def manifest_rate(name: str, fallback: float) -> float:
        if name not in base or base.get(name) is None:
            return fallback
        value = number(base.get(name))
        if value is None:
            raise QueryDataError(f"manifest cost {name} is not finite")
        return value

    def manifest_override(name: str) -> float | None:
        if name not in base or base.get(name) is None:
            return None
        value = number(base.get(name))
        if value is None:
            raise QueryDataError(f"manifest cost {name} is not finite")
        return value

    common_commission = args.commission_bps
    common_slippage = args.slippage_bps

    def cli_or_manifest_bps(
        side_value: float | None,
        common_value: float | None,
        manifest_name: str,
        fallback: float,
    ) -> float:
        value = side_value if side_value is not None else common_value
        return (
            float(value) / 10_000
            if value is not None
            else manifest_rate(manifest_name, fallback)
        )

    config = Costs(
        commission_buy=cli_or_manifest_bps(
            args.buy_commission_bps,
            common_commission,
            "commission_buy",
            0.0003,
        ),
        commission_sell=cli_or_manifest_bps(
            args.sell_commission_bps,
            common_commission,
            "commission_sell",
            0.0003,
        ),
        slippage_buy=cli_or_manifest_bps(
            args.buy_slippage_bps,
            common_slippage,
            "slippage_buy",
            0.0005,
        ),
        slippage_sell=cli_or_manifest_bps(
            args.sell_slippage_bps,
            common_slippage,
            "slippage_sell",
            0.0005,
        ),
        stamp_before_20230828=manifest_rate(
            "stamp_tax_before_20230828", 0.0010
        ),
        stamp_from_20230828=manifest_rate(
            "stamp_tax_from_20230828", 0.0005
        ),
        dividend_tax_short=manifest_rate("dividend_tax_short", 0.20),
        dividend_tax_medium=manifest_rate("dividend_tax_medium", 0.10),
        dividend_tax_long=manifest_rate("dividend_tax_long", 0.00),
        stamp_override=(
            args.stamp_duty_bps / 10_000
            if args.stamp_duty_bps is not None
            else manifest_override("stamp_tax_override")
        ),
        dividend_tax_override=(
            args.dividend_tax_rate
            if args.dividend_tax_rate is not None
            else manifest_override("dividend_tax_override")
        ),
    )
    config.validate()
    return config


def dividend_tax(entry_date: str, exit_date: str, costs: Costs) -> float:
    if costs.dividend_tax_override is not None:
        return costs.dividend_tax_override
    entry = pd.Timestamp(entry_date)
    exit_ = pd.Timestamp(exit_date)
    if exit_ < entry:
        raise QueryDataError("exit date precedes entry date")
    if exit_ <= entry + pd.DateOffset(months=1):
        return costs.dividend_tax_short
    if exit_ <= entry + pd.DateOffset(years=1):
        return costs.dividend_tax_medium
    return costs.dividend_tax_long


def stamp_tax(exit_date: str, costs: Costs) -> float:
    if costs.stamp_override is not None:
        return costs.stamp_override
    return (
        costs.stamp_before_20230828
        if exit_date < "20230828"
        else costs.stamp_from_20230828
    )


def validate_horizon(mode: str, holding_days: int) -> None:
    minimum = 0 if mode == "pre" else 1
    if not minimum <= holding_days <= MAX_HOLDING_DAYS:
        raise QueryDataError(
            f"{mode} holding-days must be {minimum}..{MAX_HOLDING_DAYS}"
        )


def modes(value: str) -> list[str]:
    return ["pre", "post"] if value == "both" else [value]


def resolve_exit(
    event: Mapping[str, Any], *, mode: str, holding_days: int
) -> dict[str, Any] | None:
    validate_horizon(mode, holding_days)
    for offset in range(holding_days, MAX_HOLDING_DAYS + 1):
        suffix = f"d{offset:02d}"
        date = normalize_date(event.get(f"path_date_{suffix}"))
        price = number(event.get(f"path_open_{suffix}"))
        if date and price is not None and price > 0 and truth(
            event.get(f"path_tradable_{suffix}")
        ):
            return {
                "exit_date": date,
                "exit_price": price,
                "requested_holding_days": holding_days,
                "actual_holding_days": offset,
                "exit_delay_days": offset - holding_days,
                "exit_reason": event.get(f"path_reason_{suffix}"),
            }
    return None


def event_return(
    event: Mapping[str, Any],
    *,
    mode: str,
    holding_days: int,
    costs: Costs,
) -> dict[str, Any] | None:
    entry_date = normalize_date(event.get(f"{mode}_entry_date"))
    entry_price = number(event.get(f"{mode}_entry_open"))
    if not entry_date or entry_price is None or entry_price <= 0:
        return None
    exit_info = resolve_exit(event, mode=mode, holding_days=holding_days)
    if exit_info is None:
        return None
    gross_cash = (
        number(event.get("gross_cash_per_share")) or 0.0
        if mode == "pre"
        else 0.0
    )
    tax_rate = (
        dividend_tax(entry_date, exit_info["exit_date"], costs)
        if mode == "pre"
        else 0.0
    )
    after_tax_cash = gross_cash * (1 - tax_rate)
    initial = entry_price * (1 + costs.commission_buy + costs.slippage_buy)
    sell_rate = (
        costs.commission_sell
        + costs.slippage_sell
        + stamp_tax(exit_info["exit_date"], costs)
    )
    terminal = exit_info["exit_price"] * (1 - sell_rate) + after_tax_cash
    gross_return = (exit_info["exit_price"] + gross_cash) / entry_price - 1
    tax_adjusted_before_trading_cost_return = (
        exit_info["exit_price"] + after_tax_cash
    ) / entry_price - 1
    net_return = terminal / initial - 1
    return {
        "event_id": event.get("event_id"),
        "ts_code": event.get("ts_code"),
        "mode": mode,
        "entry_date": entry_date,
        "entry_price": entry_price,
        **exit_info,
        "gross_cash_per_share": gross_cash,
        "after_tax_cash_per_share": after_tax_cash,
        "dividend_tax_rate": tax_rate,
        "stamp_tax_rate": stamp_tax(exit_info["exit_date"], costs),
        "gross_return": gross_return,
        "tax_adjusted_before_trading_cost_return": (
            tax_adjusted_before_trading_cost_return
        ),
        "net_return": net_return,
        "dividend_tax_drag": (
            gross_return - tax_adjusted_before_trading_cost_return
        ),
        "trading_cost_drag": (
            tax_adjusted_before_trading_cost_return - net_return
        ),
        "total_cost_drag": gross_return - net_return,
        "transaction_cost_drag": gross_return - net_return,
        "calendar_holding_days": int(
            (pd.Timestamp(exit_info["exit_date"]) - pd.Timestamp(entry_date)).days
        ),
    }


def _gross_yield(
    event: Mapping[str, Any], mode: str, *, current: bool = False
) -> float | None:
    fields = (
        ("asof_gross_yield", f"{mode}_estimated_gross_yield")
        if current
        else (f"{mode}_estimated_gross_yield",)
    )
    for field in fields:
        value = number(event.get(field))
        if value is not None:
            return value
    return None


def _yield(
    event: Mapping[str, Any],
    mode: str,
    *,
    current: bool = False,
    costs: Costs | None = None,
) -> float | None:
    if mode == "post":
        return _gross_yield(event, mode, current=current)
    if costs is not None:
        gross = _gross_yield(event, mode, current=current)
        if gross is None:
            return None
        tax = (
            costs.dividend_tax_override
            if costs.dividend_tax_override is not None
            else costs.dividend_tax_short
        )
        return gross * (1 - tax)
    fields = (
        ("asof_net_yield", "pre_estimated_net_yield")
        if current
        else ("pre_estimated_net_yield",)
    )
    for field in fields:
        value = number(event.get(field))
        if value is not None:
            return value
    return None


def _filtered_events(
    events: pd.DataFrame,
    *,
    mode: str,
    start_date: str | None,
    end_date: str | None,
    min_yield: float | None,
    selected_only: bool,
    include_ineligible: bool,
    costs: Costs,
) -> tuple[pd.DataFrame, dict[str, int]]:
    frame = events.copy()
    initial = len(frame)
    if start_date:
        frame = frame.loc[frame["ex_date"].astype(str).ge(start_date)]
    if end_date:
        frame = frame.loc[frame["ex_date"].astype(str).le(end_date)]
    date_filtered = len(frame)
    eligibility = frame[f"{mode}_eligible"].map(truth)
    ineligible_count = int((~eligibility).sum())
    reason_counts = (
        frame.loc[~eligibility, f"{mode}_reason"]
        .fillna("unspecified")
        .astype(str)
        .value_counts()
        .to_dict()
    )
    # Ineligible rows are never mixed into returns.  The flag only asks for
    # diagnostic counts/reasons, preserving comparability of computed metrics.
    frame = frame.loc[eligibility]
    eligible_filtered = len(frame)
    if selected_only:
        frame = frame.loc[frame[f"{mode}_default_rule"].map(truth)]
    if min_yield is not None:
        values = frame.apply(
            lambda row: _yield(row, mode, costs=costs), axis=1
        )
        frame = frame.loc[pd.to_numeric(values, errors="coerce").ge(min_yield)]
    return frame, {
        "input_events": int(initial),
        "after_date_filter": int(date_filtered),
        "after_eligibility_filter": int(eligible_filtered),
        "ineligible_event_count": ineligible_count,
        "ineligible_reason_counts": {
            str(key): int(value) for key, value in reason_counts.items()
        },
        "selected_events": int(len(frame)),
    }


def _observable_events(
    frame: pd.DataFrame, *, mode: str, holding_days: int
) -> pd.DataFrame:
    suffix = f"d{holding_days:02d}"
    return frame.loc[
        frame[f"{mode}_entry_date"].astype("string").notna()
        & frame["data_as_of"].astype("string").notna()
        & frame[f"{mode}_entry_date"].astype("string").le(
            frame["data_as_of"].astype("string")
        )
        & frame[f"path_date_{suffix}"].astype("string").notna()
        & frame[f"path_date_{suffix}"].astype("string").le(
            frame["data_as_of"].astype("string")
        )
    ]


def bootstrap_ci(values: Sequence[float]) -> tuple[float | None, float | None]:
    array = np.asarray(values, dtype=float)
    array = array[np.isfinite(array)]
    if array.size == 0:
        return None, None
    rng = np.random.default_rng(20260726)
    indices = rng.integers(0, array.size, size=(2000, array.size))
    means = array[indices].mean(axis=1)
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def summarize(values: Sequence[float]) -> dict[str, Any]:
    array = np.asarray(values, dtype=float)
    array = array[np.isfinite(array)]
    if array.size == 0:
        return {
            "sample_count": 0,
            "mean": None,
            "median": None,
            "std": None,
            "win_rate": None,
            "q05": None,
            "q25": None,
            "q75": None,
            "q95": None,
            "max_loss": None,
            "max_gain": None,
            "mean_ci95_low": None,
            "mean_ci95_high": None,
        }
    low, high = bootstrap_ci(array)
    return {
        "sample_count": int(array.size),
        "mean": float(array.mean()),
        "median": float(np.median(array)),
        "std": float(array.std(ddof=1)) if array.size > 1 else 0.0,
        "win_rate": float((array > 0).mean()),
        "q05": float(np.quantile(array, 0.05)),
        "q25": float(np.quantile(array, 0.25)),
        "q75": float(np.quantile(array, 0.75)),
        "q95": float(np.quantile(array, 0.95)),
        "max_loss": float(array.min()),
        "max_gain": float(array.max()),
        "mean_ci95_low": low,
        "mean_ci95_high": high,
    }


def _base_payload(
    bundle: Bundle,
    *,
    command: str,
    args: argparse.Namespace,
    costs: Costs,
) -> dict[str, Any]:
    manifest = bundle.manifest
    return {
        "metadata": {
            "command": command,
            "status": "ok",
            "skill": "skill-a-share-dividend-arb-production",
            "schema_version": manifest.get("schema_version"),
            "analysis_schema_version": ANALYSIS_SCHEMA_VERSION,
            "artifact_analysis_schema_version": manifest.get(
                "analysis_schema_version"
            ),
            "data_as_of": manifest.get("data_as_of"),
            "data_range": manifest.get("data_range"),
            "database_rows": int(len(bundle.events)),
            "data_dir": str(bundle.data_dir),
            "filters": {},
        },
        "assumptions": {
            "research_only": True,
            "price_basis": "raw_unadjusted",
            "cash_dividend_counting": "pre_once_post_none",
            "entry": {
                "pre": "record_date_open",
                "post": "ex_date_open",
            },
            "exit": "requested ex-date offset open; delay to first tradable open through D20",
            "t_plus_one": "post mode minimum holding_days is 1",
            "costs": asdict(costs),
            "cost_baseline": "manifest.default_parameters.costs_then_cli_overrides",
            "event_return_series": {
                "gross": "raw-price terminal return with pre gross dividend",
                "tax_adjusted_before_trading_cost": (
                    "gross series after dividend tax only"
                ),
                "net": (
                    "tax-adjusted series after entry/exit commissions, "
                    "slippage and date-effective sell stamp duty"
                ),
            },
            "yield_filter_basis": (
                "pre uses estimated gross yield after the effective dividend-tax "
                "assumption; post uses estimated gross yield"
            ),
            "minimum_commission_modeled": False,
            "transfer_fee_modeled": False,
            "calendar_time_research": {
                "role": (
                    "descriptive factor-style calendar-time aggregation; "
                    "not a portfolio simulation or executable backtest"
                ),
                "active_event_rule": (
                    "an event is active from its entry open through the open "
                    "immediately before its resolved exit open, or through the "
                    "last complete observable interval while pending"
                ),
                "interval": "start-date open to next-trading-date open",
                "calendar": (
                    "benchmark.parquet rows with is_trade=1 only; no weekday "
                    "calendar fallback"
                ),
                "event_weight": "min(0.05, 1 / N_t)",
                "N_t": (
                    "count of active eligible selected event records immediately "
                    "after the interval start open; overlapping events for the "
                    "same stock remain separate records"
                ),
                "invested_fraction": "N_t * event_weight",
                "cash_fraction": "1 - invested_fraction; cash return is zero",
                "reconstruction": (
                    "weights are descriptively recomputed every interval without "
                    "trades, turnover, commissions, slippage, stamp duty or "
                    "rebalancing costs"
                ),
                "return_series": [
                    "gross",
                    "tax_adjusted_before_trading_cost",
                ],
                "cash_dividend": (
                    "pre observation wealth is raw_open plus entitled cash "
                    "from ex-date onward, so recognition occurs once and cash "
                    "then persists at zero return; post adds no dividend"
                ),
                "pending_events": (
                    "pending events remain active through the last complete "
                    "observable interval; pre tax adjustment uses the short "
                    "holding-rate provisionally"
                ),
                "price_observation": (
                    "both endpoints of every included interval must have an "
                    "exact raw opening price; observable gaps fail closed"
                ),
                "not_self_financing": True,
                "not_trade_simulation": True,
            },
            "selection_thresholds": manifest.get("thresholds"),
            "methodology_governance": {
                "rule_period": [TRAIN_START, TRAIN_END],
                "method_revision_backtest": [
                    OOS_START,
                    METHOD_REVISION_CUTOFF,
                ],
                "forward_start": METHOD_FORWARD_START,
            },
            "event_mean_confidence_interval": {
                "method": "iid_event_bootstrap_percentile",
                "confidence": 0.95,
                "iterations": 2000,
                "random_seed": 20260726,
                "interpretation": (
                    "reproducible sampling-uncertainty diagnostic; not a "
                    "guaranteed return range"
                ),
                "limitation": (
                    "same-date and repeated-issuer dependence can make the "
                    "interval too narrow"
                ),
            },
            "point_in_time_scope": (
                "announcement availability is enforced, but the snapshot does not "
                "contain a full revision-history timestamp chain"
            ),
        },
        "opportunities": [],
        "historical_event_stats": [],
        "calendar_time_research": {},
        "warnings": [
            RESEARCH_DISPLAY_DISCLAIMER,
            "The local snapshot cannot independently prove historical revision "
            "chains for amended dividend terms; treat backfilled corrections as a "
            "point-in-time data limitation."
        ],
    }


def _as_of(bundle: Bundle, requested: str) -> str:
    snapshot = normalize_date(bundle.manifest.get("data_as_of"), allow_none=False)
    if requested.lower() == "latest":
        return snapshot
    explicit = normalize_date(requested, allow_none=False)
    if explicit != snapshot:
        raise QueryDataError(
            "this immutable snapshot supports opportunities only at its data_as_of; "
            "use a separately built historical snapshot for another as-of date"
        )
    return explicit


def run_opportunities(
    payload: dict[str, Any],
    bundle: Bundle,
    args: argparse.Namespace,
    costs: Costs,
) -> None:
    as_of = _as_of(bundle, args.as_of_date)
    payload["assumptions"]["opportunity_window"] = {
        "unit": "future_trading_days",
        "pre_date_field": "record_date",
        "post_date_field": "ex_date",
        "strictly_after_data_as_of": True,
    }
    trade_dates = (
        bundle.benchmark.loc[
            bundle.benchmark["is_trade"].map(truth), "date"
        ]
        .dropna()
        .astype(str)
        .sort_values()
        .unique()
        .tolist()
    )
    future = [date for date in trade_dates if date > as_of]
    if len(future) < args.lookahead_days:
        payload["warnings"].append(
            "benchmark calendar has fewer future trading days than requested"
        )
    horizon_dates = set(future[: args.lookahead_days])
    if not horizon_dates:
        payload["metadata"]["status"] = "empty"
        payload["warnings"].append("no future trading dates in local snapshot")
        return
    results: list[dict[str, Any]] = []
    for mode in modes(args.mode):
        validate_horizon(mode, args.holding_days)
        entry_field = f"{mode}_entry_date"
        for event in bundle.events.to_dict("records"):
            entry_date = normalize_date(event.get(entry_field))
            if entry_date not in horizon_dates:
                continue
            eligible = truth(event.get(f"{mode}_eligible"))
            if not eligible and not args.include_ineligible:
                continue
            estimated = _yield(event, mode, current=True, costs=costs)
            estimated_gross = _gross_yield(event, mode, current=True)
            meets_default = truth(event.get(f"{mode}_default_rule"))
            if (
                args.min_yield is None
                and not meets_default
                and not args.include_ineligible
            ):
                continue
            if args.min_yield is not None and (
                estimated is None or estimated < args.min_yield
            ):
                continue
            suffix = f"d{args.holding_days:02d}"
            results.append(
                {
                    "event_id": event.get("event_id"),
                    "ts_code": event.get("ts_code"),
                    "stock_name": event.get("stock_name"),
                    "event_status": event.get("event_status"),
                    "mode": mode,
                    "announcement_date": normalize_date(event.get("announcement_date")),
                    "record_date": normalize_date(event.get("record_date")),
                    "ex_date": normalize_date(event.get("ex_date")),
                    "payment_date": normalize_date(event.get("payment_date")),
                    "gross_cash_per_share": number(
                        event.get("gross_cash_per_share")
                    ),
                    "estimated_gross_yield": estimated_gross,
                    "estimated_net_yield": (
                        estimated if mode == "pre" else None
                    ),
                    "ranking_yield": estimated,
                    "median_amount_20d": number(
                        event.get("asof_median_amount_20d")
                    )
                    or number(event.get(f"{mode}_median_amount_20d")),
                    "expected_entry_date": entry_date,
                    "expected_exit_date": normalize_date(
                        event.get(f"path_date_{suffix}")
                    ),
                    "requested_holding_days": args.holding_days,
                    "meets_default_rule": meets_default,
                    "eligible": eligible,
                    "entry_tradability_known": event.get(
                        f"{mode}_entry_tradable"
                    )
                    is not None,
                    "rejection_or_risk_reasons": event.get(f"{mode}_reason"),
                    "data_as_of": event.get("data_as_of"),
                }
            )
    results.sort(
        key=lambda item: (
            item["ranking_yield"] is None,
            -(
                item["ranking_yield"]
                if item["ranking_yield"] is not None
                else -math.inf
            ),
            item["expected_entry_date"] or "",
            item["ts_code"] or "",
        )
    )
    for rank, item in enumerate(results, 1):
        item["rank"] = rank
    payload["opportunities"] = results
    payload["metadata"]["filters"] = {
        "as_of_date": as_of,
        "lookahead_days": args.lookahead_days,
        "mode": args.mode,
        "holding_days": args.holding_days,
        "min_yield": args.min_yield,
        "include_ineligible": args.include_ineligible,
    }
    if not results:
        payload["metadata"]["status"] = "empty"
        payload["warnings"].append("no research opportunities matched the filters")
    elif any(not item["eligible"] for item in results):
        payload["metadata"]["status"] = "partial"
        payload["warnings"].append(
            "output includes ineligible events by explicit request"
        )


def run_stats(
    payload: dict[str, Any],
    bundle: Bundle,
    args: argparse.Namespace,
    costs: Costs,
) -> None:
    payload["assumptions"].pop("event_mean_confidence_interval", None)
    payload["assumptions"].pop("calendar_time_research", None)
    event_series = payload["assumptions"].get("event_return_series")
    if isinstance(event_series, Mapping):
        payload["assumptions"]["event_return_series"] = {
            key: value
            for key, value in event_series.items()
            if key in {"gross", "net"}
        }
    start = normalize_date(args.start_date) if args.start_date else None
    end = (
        normalize_date(args.end_date)
        if args.end_date
        else normalize_date(bundle.manifest.get("data_as_of"), allow_none=False)
    )
    output: list[dict[str, Any]] = []
    total_completed = 0
    selections: dict[str, Any] = {}
    effective_thresholds: dict[str, Any] = {}
    manifest_thresholds = bundle.manifest.get("thresholds", {})
    if not isinstance(manifest_thresholds, Mapping):
        manifest_thresholds = {}
    for mode in modes(args.mode):
        validate_horizon(mode, args.holding_days)
        frame, selection = _filtered_events(
            bundle.events,
            mode=mode,
            start_date=start,
            end_date=end,
            min_yield=args.min_yield,
            selected_only=args.min_yield is None,
            include_ineligible=args.include_ineligible,
            costs=costs,
        )
        threshold_field = (
            "pre_estimated_net_yield"
            if mode == "pre"
            else "post_estimated_gross_yield"
        )
        effective_threshold = (
            float(args.min_yield)
            if args.min_yield is not None
            else number(manifest_thresholds.get(threshold_field))
        )
        effective_thresholds[mode] = {
            "field": threshold_field,
            "value": effective_threshold,
            "source": (
                "explicit_min_yield"
                if args.min_yield is not None
                else "mode_default_rule"
            ),
            "eligible_required": True,
        }
        selection["selected_events_in_observable_window"] = int(len(frame))
        frame = _observable_events(
            frame, mode=mode, holding_days=args.holding_days
        )
        selection["observable_events"] = int(len(frame))
        selection["effective_threshold"] = effective_thresholds[mode]
        selections[mode] = selection
        returns: list[dict[str, Any]] = []
        for event in frame.to_dict("records"):
            item = event_return(
                event,
                mode=mode,
                holding_days=args.holding_days,
                costs=costs,
            )
            if item is not None:
                item["ex_date"] = normalize_date(
                    event.get("ex_date"), allow_none=False
                )
                returns.append(item)
        total_completed += len(returns)
        years = sorted({str(item["ex_date"])[:4] for item in returns})
        periods: list[tuple[str, list[dict[str, Any]]]] = [
            (
                year,
                [
                    item
                    for item in returns
                    if str(item["ex_date"]).startswith(year)
                ],
            )
            for year in years
        ]
        if returns:
            periods.append(("all", returns))
        for period, period_returns in periods:
            gross = np.asarray(
                [float(item["gross_return"]) for item in period_returns],
                dtype=float,
            )
            net = np.asarray(
                [float(item["net_return"]) for item in period_returns],
                dtype=float,
            )
            output.append(
                {
                    "mode": mode,
                    "period": period,
                    "holding_days": args.holding_days,
                    "event_count": int(net.size),
                    "gross_mean": float(gross.mean()),
                    "net_mean": float(net.mean()),
                    "net_median": float(np.median(net)),
                    "net_std": (
                        float(net.std(ddof=1)) if net.size > 1 else 0.0
                    ),
                    "net_win_rate": float((net > 0).mean()),
                    "net_q05": float(np.quantile(net, 0.05)),
                    "net_q25": float(np.quantile(net, 0.25)),
                    "net_q75": float(np.quantile(net, 0.75)),
                    "net_q95": float(np.quantile(net, 0.95)),
                    "net_min": float(net.min()),
                    "net_max": float(net.max()),
                }
            )
    payload["historical_event_stats"] = output
    payload["metadata"]["filters"] = {
        "mode": args.mode,
        "holding_days": args.holding_days,
        "start_date": start,
        "end_date": end,
        "min_yield": args.min_yield,
        "selection_policy": (
            "explicit_min_yield_replaces_default_rule"
            if args.min_yield is not None
            else "mode_default_rule"
        ),
        "effective_thresholds": effective_thresholds,
        "grouping_date": "ex_date",
        "include_ineligible": args.include_ineligible,
        "selection_counts": selections,
    }
    if total_completed == 0:
        payload["metadata"]["status"] = "empty"
        payload["warnings"].append("no completed historical events matched the filters")
    if args.include_ineligible:
        payload["warnings"].append(
            "ineligible events are reported in selection counts only and are not "
            "mixed into return statistics"
        )


def _research_market_calendar(bundle: Bundle) -> list[str]:
    """Return observable trading dates usable as open-to-next-open boundaries."""

    frame = bundle.benchmark.copy()
    frame = frame.loc[
        frame["is_trade"].map(truth)
        & pd.to_numeric(frame["open"], errors="coerce").gt(0)
    ]
    frame = frame.loc[
        frame["date"].astype(str).le(
            normalize_date(bundle.manifest.get("data_as_of"), allow_none=False)
        )
    ]
    dates = sorted(set(frame["date"].astype(str)))
    if len(dates) < 2:
        raise QueryDataError(
            "benchmark has fewer than two observable research-calendar opens"
        )
    return dates


def _event_open_map(event: Mapping[str, Any], *, mode: str) -> dict[str, float]:
    """Map the event's observable raw opening prices by trading date."""

    result: dict[str, float] = {}
    entry_date = normalize_date(event.get(f"{mode}_entry_date"))
    entry_open = number(event.get(f"{mode}_entry_open"))
    if entry_date and entry_open is not None and entry_open > 0:
        result[entry_date] = entry_open
    for offset in range(MAX_HOLDING_DAYS + 1):
        suffix = f"d{offset:02d}"
        path_date = normalize_date(event.get(f"path_date_{suffix}"))
        path_open = number(event.get(f"path_open_{suffix}"))
        if path_date and path_open is not None and path_open > 0:
            result[path_date] = path_open
    return result


def _research_constituent_intervals(
    frame: pd.DataFrame,
    *,
    market_dates: Sequence[str],
    mode: str,
    holding_days: int,
    costs: Costs,
) -> pd.DataFrame:
    """Build one factor-style constituent row per active open-to-open interval."""

    validate_horizon(mode, holding_days)
    date_to_index = {value: index for index, value in enumerate(market_dates)}
    rows: list[dict[str, Any]] = []
    for event in frame.to_dict("records"):
        entry_date = normalize_date(event.get(f"{mode}_entry_date"))
        entry_open = number(event.get(f"{mode}_entry_open"))
        data_as_of = normalize_date(event.get("data_as_of"))
        if entry_date is None or data_as_of is None:
            raise QueryDataError(
                "selected research event has an invalid entry/data date: "
                f"event_id={event.get('event_id')}"
            )
        if entry_date > data_as_of:
            continue
        if entry_open is None or entry_open <= 0:
            raise QueryDataError(
                "observable research entry lacks an exact raw opening price: "
                f"event_id={event.get('event_id')}, date={entry_date}"
            )
        exit_info = resolve_exit(
            event, mode=mode, holding_days=holding_days
        )
        d20_date = normalize_date(event.get("path_date_d20"))
        status = "completed" if exit_info is not None else "pending"
        if exit_info is None:
            if d20_date is None:
                raise QueryDataError(
                    "observable event has no resolved exit and no D20 "
                    f"calendar boundary: event_id={event.get('event_id')}"
                )
            if d20_date <= data_as_of:
                raise QueryDataError(
                    "event remained unexitable after observable D20; "
                    f"calendar-time research fails closed: event_id="
                    f"{event.get('event_id')}, d20_date={d20_date}"
                )
            observation_end_candidates = [
                value
                for value in market_dates
                if entry_date <= value <= data_as_of
            ]
            if not observation_end_candidates:
                continue
            observation_end_date = observation_end_candidates[-1]
            exit_date: str | None = None
            actual_holding_days: int | None = None
            exit_delay_days: int | None = None
        else:
            exit_date = str(exit_info["exit_date"])
            observation_end_date = exit_date
            actual_holding_days = int(exit_info["actual_holding_days"])
            exit_delay_days = int(exit_info["exit_delay_days"])
        if (
            entry_date not in date_to_index
            or observation_end_date not in date_to_index
            or date_to_index[observation_end_date]
            < date_to_index[entry_date]
        ):
            raise QueryDataError(
                "observable research interval cannot be uniquely aligned "
                f"to the benchmark trading calendar: event_id="
                f"{event.get('event_id')}, entry_date={entry_date}, "
                f"observation_end_date={observation_end_date}"
            )
        event_opens = _event_open_map(event, mode=mode)
        event_opens[entry_date] = entry_open
        if exit_info is not None and exit_date is not None:
            event_opens[exit_date] = float(exit_info["exit_price"])
        start_index = date_to_index[entry_date]
        observation_end_index = date_to_index[observation_end_date]
        relevant_dates = list(
            market_dates[start_index : observation_end_index + 1]
        )

        exact_opens: list[float] = []
        for current_date in relevant_dates:
            observed = event_opens.get(current_date)
            if observed is None or observed <= 0:
                raise QueryDataError(
                    "observable calendar-time interval lacks an exact raw "
                    f"opening price: event_id={event.get('event_id')}, "
                    f"date={current_date}"
                )
            exact_opens.append(float(observed))

        gross_cash = (
            number(event.get("gross_cash_per_share")) or 0.0
            if mode == "pre"
            else 0.0
        )
        tax_adjustment_provisional = bool(
            mode == "pre" and status == "pending"
        )
        if mode == "pre" and exit_date is not None:
            tax_rate = dividend_tax(entry_date, exit_date, costs)
        elif mode == "pre":
            tax_rate = (
                costs.dividend_tax_override
                if costs.dividend_tax_override is not None
                else costs.dividend_tax_short
            )
        else:
            tax_rate = 0.0
        after_tax_cash = gross_cash * (1 - tax_rate)
        ex_date = normalize_date(event.get("ex_date"))
        cash_applied = False
        for offset in range(len(relevant_dates) - 1):
            interval_date = relevant_dates[offset]
            next_date = relevant_dates[offset + 1]
            start_open = exact_opens[offset]
            next_open = exact_opens[offset + 1]
            gross_cash_at_start = (
                gross_cash
                if mode == "pre" and ex_date and interval_date >= ex_date
                else 0.0
            )
            gross_cash_at_next = (
                gross_cash
                if mode == "pre" and ex_date and next_date >= ex_date
                else 0.0
            )
            after_tax_cash_at_start = (
                after_tax_cash
                if mode == "pre" and ex_date and interval_date >= ex_date
                else 0.0
            )
            after_tax_cash_at_next = (
                after_tax_cash
                if mode == "pre" and ex_date and next_date >= ex_date
                else 0.0
            )
            apply_cash = bool(
                mode == "pre"
                and not cash_applied
                and ex_date
                and interval_date < ex_date <= next_date
            )
            gross_cash_applied = gross_cash if apply_cash else 0.0
            after_tax_cash_applied = after_tax_cash if apply_cash else 0.0
            if apply_cash:
                cash_applied = True
            gross_wealth_start = start_open + gross_cash_at_start
            gross_wealth_next = next_open + gross_cash_at_next
            tax_adjusted_wealth_start = (
                start_open + after_tax_cash_at_start
            )
            tax_adjusted_wealth_next = (
                next_open + after_tax_cash_at_next
            )
            gross_return = gross_wealth_next / gross_wealth_start - 1
            tax_adjusted_return = (
                tax_adjusted_wealth_next
                / tax_adjusted_wealth_start
                - 1
            )
            stock_name = event.get("stock_name")
            if stock_name is None:
                stock_name = event.get("name")
            rows.append(
                {
                    "date": interval_date,
                    "next_date": next_date,
                    "mode": mode,
                    "event_id": str(event.get("event_id")),
                    "ts_code": str(event.get("ts_code")),
                    "name": stock_name,
                    "entry_date": entry_date,
                    "exit_date": exit_date,
                    "observation_end_date": observation_end_date,
                    "status": status,
                    "tax_adjustment_provisional": (
                        tax_adjustment_provisional
                    ),
                    "dividend_tax_rate": float(tax_rate),
                    "requested_holding_days": int(holding_days),
                    "actual_holding_days": actual_holding_days,
                    "exit_delay_days": exit_delay_days,
                    "start_open": float(start_open),
                    "next_open": float(next_open),
                    "gross_cash_per_share_applied": float(
                        gross_cash_applied
                    ),
                    "after_tax_cash_per_share_applied": float(
                        after_tax_cash_applied
                    ),
                    "gross_observation_wealth_start": float(
                        gross_wealth_start
                    ),
                    "gross_observation_wealth_next": float(
                        gross_wealth_next
                    ),
                    "tax_adjusted_observation_wealth_start": float(
                        tax_adjusted_wealth_start
                    ),
                    "tax_adjusted_observation_wealth_next": float(
                        tax_adjusted_wealth_next
                    ),
                    "gross_event_return": float(gross_return),
                    "tax_adjusted_before_trading_cost_event_return": float(
                        tax_adjusted_return
                    ),
                }
            )
        if (
            mode == "pre"
            and gross_cash > 0
            and ex_date is not None
            and ex_date <= observation_end_date
            and not cash_applied
        ):
            raise QueryDataError(
                "observable pre event did not recognize its dividend on the "
                f"ex-date boundary: event_id={event.get('event_id')}"
            )
    columns = [
        "date",
        "next_date",
        "mode",
        "event_id",
        "ts_code",
        "name",
        "entry_date",
        "exit_date",
        "observation_end_date",
        "status",
        "tax_adjustment_provisional",
        "dividend_tax_rate",
        "requested_holding_days",
        "actual_holding_days",
        "exit_delay_days",
        "start_open",
        "next_open",
        "gross_cash_per_share_applied",
        "after_tax_cash_per_share_applied",
        "gross_observation_wealth_start",
        "gross_observation_wealth_next",
        "tax_adjusted_observation_wealth_start",
        "tax_adjusted_observation_wealth_next",
        "gross_event_return",
        "tax_adjusted_before_trading_cost_event_return",
    ]
    return pd.DataFrame(rows, columns=columns)


def _calendar_time_aggregate(
    constituents: pd.DataFrame,
    *,
    market_dates: Sequence[str],
    mode: str,
    start_date: str,
    end_date: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Aggregate active event observations using the frozen dynamic-N rule."""

    interval_dates = [
        value
        for value in market_dates[:-1]
        if start_date <= value <= end_date
    ]
    next_by_date = {
        market_dates[index]: market_dates[index + 1]
        for index in range(len(market_dates) - 1)
    }
    clipped = constituents.loc[
        constituents["date"].astype(str).isin(interval_dates)
    ].copy()
    counts = (
        clipped.groupby("date", sort=False)["event_id"].size().to_dict()
        if not clipped.empty
        else {}
    )
    daily_rows: list[dict[str, Any]] = []
    for interval_date in interval_dates:
        active_count = int(counts.get(interval_date, 0))
        event_weight = (
            min(RESEARCH_MAX_EVENT_WEIGHT, 1.0 / active_count)
            if active_count
            else 0.0
        )
        invested_fraction = active_count * event_weight
        day_rows = clipped.loc[
            clipped["date"].astype(str).eq(interval_date)
        ]
        gross_return = (
            event_weight
            * pd.to_numeric(
                day_rows["gross_event_return"], errors="coerce"
            ).sum()
            if active_count
            else 0.0
        )
        tax_adjusted_return = (
            event_weight
            * pd.to_numeric(
                day_rows[
                    "tax_adjusted_before_trading_cost_event_return"
                ],
                errors="coerce",
            ).sum()
            if active_count
            else 0.0
        )
        daily_rows.append(
            {
                "date": interval_date,
                "next_date": next_by_date[interval_date],
                "mode": mode,
                "active_event_count": active_count,
                "event_weight": float(event_weight),
                "invested_fraction": float(invested_fraction),
                "cash_fraction": float(1.0 - invested_fraction),
                "gross_return": float(gross_return),
                "tax_adjusted_before_trading_cost_return": float(
                    tax_adjusted_return
                ),
            }
        )
        if active_count:
            mask = clipped["date"].astype(str).eq(interval_date)
            clipped.loc[mask, "event_weight"] = event_weight
            clipped.loc[mask, "gross_contribution"] = (
                pd.to_numeric(
                    clipped.loc[mask, "gross_event_return"],
                    errors="coerce",
                )
                * event_weight
            )
            clipped.loc[
                mask,
                "tax_adjusted_before_trading_cost_contribution",
            ] = (
                pd.to_numeric(
                    clipped.loc[
                        mask,
                        "tax_adjusted_before_trading_cost_event_return",
                    ],
                    errors="coerce",
                )
                * event_weight
            )
    daily = pd.DataFrame(daily_rows)
    if not daily.empty:
        daily["gross_index"] = (
            1.0
            + pd.to_numeric(daily["gross_return"], errors="coerce")
        ).cumprod()
        daily["tax_adjusted_before_trading_cost_index"] = (
            1.0
            + pd.to_numeric(
                daily["tax_adjusted_before_trading_cost_return"],
                errors="coerce",
            )
        ).cumprod()
    return daily, clipped


def _research_series_metrics(
    daily: pd.DataFrame, *, return_column: str, index_column: str
) -> dict[str, Any]:
    if daily.empty:
        return {
            "calendar_interval_count": 0,
            "interval_start_date": None,
            "interval_end_date": None,
            "cumulative_compounded_change": None,
            "annualized_compounded_change": None,
            "annualized_arithmetic_mean": None,
            "annualized_volatility": None,
            "descriptive_sharpe_zero_cash_rate": None,
            "maximum_descriptive_index_drawdown": None,
            "mean_interval_return": None,
            "positive_interval_fraction": None,
        }
    returns = pd.to_numeric(daily[return_column], errors="coerce")
    index = pd.to_numeric(daily[index_column], errors="coerce")
    if returns.isna().any() or index.isna().any():
        raise QueryDataError(
            f"non-finite values in calendar-time research {return_column}"
        )
    final_index = float(index.iloc[-1])
    annualized = (
        final_index ** (252.0 / len(daily)) - 1
        if final_index > 0
        else None
    )
    annualized_mean = float(returns.mean() * 252.0)
    annualized_volatility = (
        float(returns.std(ddof=1) * math.sqrt(252))
        if len(returns) > 1
        else 0.0
    )
    sharpe = (
        annualized_mean / annualized_volatility
        if annualized_volatility > 0
        else None
    )
    running_peak = np.maximum.accumulate(
        np.concatenate(([1.0], index.to_numpy(dtype=float)))
    )[1:]
    drawdown = index.to_numpy(dtype=float) / running_peak - 1
    return {
        "calendar_interval_count": int(len(daily)),
        "interval_start_date": str(daily.iloc[0]["date"]),
        "interval_end_date": str(daily.iloc[-1]["next_date"]),
        "cumulative_compounded_change": final_index - 1,
        "annualized_compounded_change": annualized,
        "annualized_arithmetic_mean": annualized_mean,
        "annualized_volatility": annualized_volatility,
        "descriptive_sharpe_zero_cash_rate": sharpe,
        "maximum_descriptive_index_drawdown": float(np.min(drawdown)),
        "mean_interval_return": float(returns.mean()),
        "positive_interval_fraction": float(returns.gt(0).mean()),
    }


def run_research(
    payload: dict[str, Any],
    bundle: Bundle,
    args: argparse.Namespace,
    costs: Costs,
) -> None:
    """Run the factor-style dynamic-N calendar-time aggregation."""

    start = normalize_date(args.start_date or TRAIN_START, allow_none=False)
    end = normalize_date(
        args.end_date or bundle.manifest.get("data_as_of"),
        allow_none=False,
    )
    data_as_of = normalize_date(
        bundle.manifest.get("data_as_of"), allow_none=False
    )
    if start > end:
        raise QueryDataError("research start-date must not exceed end-date")
    if end > data_as_of:
        raise QueryDataError("research end-date exceeds local data_as_of")
    market_dates = _research_market_calendar(bundle)
    if end < market_dates[0] or start >= market_dates[-1]:
        raise QueryDataError(
            "requested range has no observable open-to-next-open interval"
        )
    output: dict[str, Any] = {}
    any_active = False
    total_pending_events = 0
    for mode in modes(args.mode):
        validate_horizon(mode, args.holding_days)
        frame, selection = _filtered_events(
            bundle.events,
            mode=mode,
            start_date=None,
            end_date=None,
            min_yield=args.min_yield,
            selected_only=args.min_yield is None,
            include_ineligible=args.include_ineligible,
            costs=costs,
        )
        constituents = _research_constituent_intervals(
            frame,
            market_dates=market_dates,
            mode=mode,
            holding_days=args.holding_days,
            costs=costs,
        )
        daily, clipped = _calendar_time_aggregate(
            constituents,
            market_dates=market_dates,
            mode=mode,
            start_date=start,
            end_date=end,
        )
        unique_events = (
            int(clipped["event_id"].nunique()) if not clipped.empty else 0
        )
        pending_events = (
            int(
                clipped.loc[
                    clipped["status"].astype(str).eq("pending"),
                    "event_id",
                ].nunique()
            )
            if not clipped.empty
            else 0
        )
        total_pending_events += pending_events
        any_active = any_active or unique_events > 0
        active_counts = (
            pd.to_numeric(
                daily["active_event_count"], errors="coerce"
            )
            if not daily.empty
            else pd.Series(dtype=float)
        )
        output[mode] = {
            "holding_days": int(args.holding_days),
            "selection_rule": (
                {"min_yield": args.min_yield}
                if args.min_yield is not None
                else {
                    "frozen_default_rule": True,
                    "thresholds": bundle.manifest.get("thresholds"),
                }
            ),
            "selection_counts": {
                **selection,
                "events_with_active_intervals_in_range": unique_events,
                "pending_events_with_active_intervals_in_range": (
                    pending_events
                ),
                "event_interval_observations_in_range": int(len(clipped)),
            },
            "calendar_diagnostics": {
                "calendar_interval_count": int(len(daily)),
                "active_interval_count": (
                    int(active_counts.gt(0).sum())
                    if not active_counts.empty
                    else 0
                ),
                "zero_active_interval_count": (
                    int(active_counts.eq(0).sum())
                    if not active_counts.empty
                    else 0
                ),
                "maximum_active_event_count": (
                    int(active_counts.max())
                    if not active_counts.empty
                    else 0
                ),
                "mean_active_event_count_all_intervals": (
                    float(active_counts.mean())
                    if not active_counts.empty
                    else None
                ),
                "mean_invested_fraction": (
                    float(
                        pd.to_numeric(
                            daily["invested_fraction"], errors="coerce"
                        ).mean()
                    )
                    if not daily.empty
                    else None
                ),
                "maximum_invested_fraction": (
                    float(
                        pd.to_numeric(
                            daily["invested_fraction"], errors="coerce"
                        ).max()
                    )
                    if not daily.empty
                    else None
                ),
            },
            "descriptive_series_statistics": {
                "gross": _research_series_metrics(
                    daily,
                    return_column="gross_return",
                    index_column="gross_index",
                ),
                "tax_adjusted_before_trading_cost": _research_series_metrics(
                    daily,
                    return_column=(
                        "tax_adjusted_before_trading_cost_return"
                    ),
                    index_column=(
                        "tax_adjusted_before_trading_cost_index"
                    ),
                ),
            },
            "daily": (
                json_safe(daily.to_dict("records"))
                if args.include_daily
                else []
            ),
        }
    payload["calendar_time_research"] = {
        "classification": (
            "descriptive_factor_style_calendar_time_aggregation"
        ),
        "is_portfolio_backtest": False,
        "is_self_financing_simulation": False,
        "is_executable_strategy_result": False,
        "interpretation_warning": RESEARCH_DISPLAY_DISCLAIMER,
        "calculation": {
            "interval": "start-date open to next-trading-date open",
            "date_semantics": (
                "date is the interval-start trading date; next_date is the "
                "trading date on which the interval return is realized"
            ),
            "calendar": (
                "benchmark.parquet is_trade=1 only; no weekday-calendar "
                "fallback"
            ),
            "N_t": (
                "all active eligible selected event records immediately after "
                "the start open; no slots, no skipped events, and overlapping "
                "same-stock events remain separate"
            ),
            "event_weight": "min(0.05, 1 / N_t)",
            "invested_fraction": "N_t * event_weight",
            "cash_fraction": "1 - invested_fraction",
            "daily_reconstruction": (
                "costless descriptive reconstruction; no transactions are "
                "generated"
            ),
            "gross": (
                "event observation wealth V(d)=raw_open(d)+gross_cash*"
                "1[d>=ex_date] for pre, and V(d)=raw_open(d) for post; "
                "interval return is V(next_date)/V(date)-1"
            ),
            "tax_adjusted_before_trading_cost": (
                "same observation-wealth ratio with pre cash reduced by the "
                "applicable dividend-tax assumption; no trading costs"
            ),
            "post_dividend": "none",
            "pending_event_treatment": (
                "include through the last complete observable interval; pending "
                "pre rows use the short holding-rate tax adjustment "
                "provisionally; observable D20 without an exit fails closed"
            ),
            "price_observation": (
                "both interval endpoints require exact raw opening prices; "
                "any observable gap fails closed"
            ),
        },
        "modes": output,
    }
    payload["metadata"]["filters"] = {
        "mode": args.mode,
        "holding_days": int(args.holding_days),
        "start_date": start,
        "end_date": end,
        "min_yield": args.min_yield,
        "include_ineligible_diagnostics": args.include_ineligible,
        "include_daily": bool(args.include_daily),
    }
    if not any_active:
        payload["metadata"]["status"] = "empty"
        payload["warnings"].append(
            "no selected events have active calendar-time intervals in the "
            "requested range"
        )
    if total_pending_events:
        payload["warnings"].append(
            f"{total_pending_events} pending event(s) are included only through "
            "their last complete observable interval; pending pre-event tax "
            "adjustments use the short holding-rate provisionally"
        )
    if args.include_ineligible:
        payload["warnings"].append(
            "--include-ineligible adds diagnostic counts only; ineligible "
            "events are never included in research returns"
        )
    trading_cost_overrides = any(
        getattr(args, name, None) is not None
        for name in (
            "commission_bps",
            "buy_commission_bps",
            "sell_commission_bps",
            "slippage_bps",
            "buy_slippage_bps",
            "sell_slippage_bps",
            "stamp_duty_bps",
        )
    )
    if trading_cost_overrides:
        payload["warnings"].append(
            "commission, slippage and stamp-duty options do not affect "
            "calendar-time research; only the dividend-tax assumption affects "
            "tax_adjusted_before_trading_cost"
        )


def _validate_stored_research(
    daily: pd.DataFrame, constituents: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    daily_required = {
        "date",
        "next_date",
        "mode",
        "active_event_count",
        "event_weight",
        "invested_fraction",
        "cash_fraction",
        "gross_return",
        "tax_adjusted_before_trading_cost_return",
        "gross_index",
        "tax_adjusted_before_trading_cost_index",
    }
    constituent_required = {
        "date",
        "next_date",
        "mode",
        "event_id",
        "ts_code",
        "name",
        "entry_date",
        "exit_date",
        "status",
        "tax_adjustment_provisional",
        "start_open",
        "next_open",
        "gross_cash_per_share_applied",
        "after_tax_cash_per_share_applied",
        "gross_event_return",
        "tax_adjusted_before_trading_cost_event_return",
        "event_weight",
        "gross_contribution",
        "tax_adjusted_before_trading_cost_contribution",
    }
    daily_missing = sorted(daily_required.difference(daily.columns))
    constituent_missing = sorted(
        constituent_required.difference(constituents.columns)
    )
    if "price_marking" in constituents.columns:
        raise QueryDataError(
            "research_constituents.parquet must not contain a price_marking "
            "fallback field; exact raw opens are required"
        )
    if daily_missing:
        raise QueryDataError(
            "reports/research_daily.parquet schema missing columns: "
            f"{daily_missing}"
        )
    if constituent_missing:
        raise QueryDataError(
            "reports/research_constituents.parquet schema missing columns: "
            f"{constituent_missing}"
        )
    if (
        constituents["name"].isna().any()
        or constituents["name"].astype(str).str.strip().eq("").any()
    ):
        raise QueryDataError(
            "research_constituents.parquet contains an empty stock name"
        )
    valid_status = constituents["status"].astype(str).isin(
        ("completed", "pending")
    )
    if not valid_status.all():
        raise QueryDataError(
            "research_constituents.parquet contains invalid status values"
        )
    provisional = constituents["tax_adjustment_provisional"].map(truth)
    invalid_provisional = provisional & ~(
        constituents["mode"].astype(str).eq("pre")
        & constituents["status"].astype(str).eq("pending")
    )
    expected_provisional = (
        constituents["mode"].astype(str).eq("pre")
        & constituents["status"].astype(str).eq("pending")
    )
    if invalid_provisional.any() or (
        expected_provisional & ~provisional
    ).any():
        raise QueryDataError(
            "tax_adjustment_provisional must be true exactly for pending "
            "pre rows"
        )
    daily = daily.copy()
    constituents = constituents.copy()
    for frame, label in (
        (daily, "research_daily.parquet"),
        (constituents, "research_constituents.parquet"),
    ):
        frame["date"] = frame["date"].map(normalize_date)
        frame["next_date"] = frame["next_date"].map(normalize_date)
        if frame[["date", "next_date"]].isna().any(axis=None):
            raise QueryDataError(f"{label} contains invalid dates")
        frame["mode"] = frame["mode"].astype(str)
        if not frame["mode"].isin(("pre", "post")).all():
            raise QueryDataError(f"{label} contains invalid mode values")
        if not frame["next_date"].astype(str).gt(
            frame["date"].astype(str)
        ).all():
            raise QueryDataError(
                f"{label} contains non-forward open intervals"
            )
    if daily.duplicated(["date", "mode"]).any():
        raise QueryDataError(
            "research_daily.parquet contains duplicate date/mode keys"
        )
    if constituents.duplicated(["date", "mode", "event_id"]).any():
        raise QueryDataError(
            "research_constituents.parquet contains duplicate "
            "date/mode/event_id keys"
        )
    numeric_daily = [
        "active_event_count",
        "event_weight",
        "invested_fraction",
        "cash_fraction",
        "gross_return",
        "tax_adjusted_before_trading_cost_return",
        "gross_index",
        "tax_adjusted_before_trading_cost_index",
    ]
    numeric_constituents = [
        "start_open",
        "next_open",
        "gross_cash_per_share_applied",
        "after_tax_cash_per_share_applied",
        "gross_event_return",
        "tax_adjusted_before_trading_cost_event_return",
        "event_weight",
        "gross_contribution",
        "tax_adjusted_before_trading_cost_contribution",
    ]
    for frame, columns, label in (
        (daily, numeric_daily, "research_daily.parquet"),
        (
            constituents,
            numeric_constituents,
            "research_constituents.parquet",
        ),
    ):
        for column in columns:
            values = pd.to_numeric(frame[column], errors="coerce")
            if values.isna().any() or (~np.isfinite(values)).any():
                raise QueryDataError(
                    f"{label} contains non-finite {column}"
                )
            frame[column] = values
    if (
        constituents["start_open"].le(0).any()
        or constituents["next_open"].le(0).any()
    ):
        raise QueryDataError(
            "research_constituents.parquet contains non-positive raw opens"
        )
    raw_count = daily["active_event_count"]
    expected_count = raw_count.round().astype(int)
    if (
        raw_count.lt(0).any()
        or not np.allclose(
            raw_count, expected_count, rtol=0, atol=1e-12
        )
    ):
        raise QueryDataError(
            "stored active_event_count must contain non-negative integers"
        )
    actual_count = (
        constituents.groupby(["date", "mode"]).size().rename("actual")
    )
    actual_aligned = (
        daily.set_index(["date", "mode"])
        .index.to_frame(index=False)
        .merge(
            actual_count.reset_index(),
            how="left",
            on=["date", "mode"],
        )["actual"]
        .fillna(0)
        .astype(int)
    )
    if not np.array_equal(expected_count.to_numpy(), actual_aligned.to_numpy()):
        raise QueryDataError(
            "stored active_event_count does not match constituent row counts"
        )
    expected_weight = expected_count.map(
        lambda count: (
            min(RESEARCH_MAX_EVENT_WEIGHT, 1.0 / count)
            if count
            else 0.0
        )
    )
    if not np.allclose(
        daily["event_weight"], expected_weight, rtol=0, atol=1e-12
    ):
        raise QueryDataError(
            "stored event_weight violates min(0.05, 1/N_t)"
        )
    expected_invested = expected_count * expected_weight
    if not np.allclose(
        daily["invested_fraction"],
        expected_invested,
        rtol=0,
        atol=1e-12,
    ) or not np.allclose(
        daily["cash_fraction"],
        1.0 - expected_invested,
        rtol=0,
        atol=1e-12,
    ):
        raise QueryDataError(
            "stored invested/cash fractions violate the dynamic-N rule"
        )
    if daily["invested_fraction"].gt(1 + 1e-12).any():
        raise QueryDataError(
            "stored invested_fraction exceeds one"
        )
    constituent_keys = constituents[["date", "mode"]]
    if not constituents.empty:
        stored_weights = constituents["event_weight"].to_numpy(dtype=float)
        joined_weights = constituent_keys.merge(
            daily[["date", "mode", "event_weight"]],
            how="left",
            on=["date", "mode"],
            validate="many_to_one",
        )["event_weight"].to_numpy(dtype=float)
        if (
            np.isnan(joined_weights).any()
            or not np.allclose(
                stored_weights, joined_weights, rtol=0, atol=1e-12
            )
        ):
            raise QueryDataError(
                "stored constituent event_weight does not match its daily row"
            )
    contributions = (
        constituents.groupby(["date", "mode"], as_index=False)[
            [
                "gross_contribution",
                "tax_adjusted_before_trading_cost_contribution",
            ]
        ]
        .sum()
        if not constituents.empty
        else pd.DataFrame(
            columns=[
                "date",
                "mode",
                "gross_contribution",
                "tax_adjusted_before_trading_cost_contribution",
            ]
        )
    )
    contribution_check = daily.merge(
        contributions,
        how="left",
        on=["date", "mode"],
        validate="one_to_one",
    ).fillna(
        {
            "gross_contribution": 0.0,
            "tax_adjusted_before_trading_cost_contribution": 0.0,
        }
    )
    if not np.allclose(
        contribution_check["gross_return"],
        contribution_check["gross_contribution"],
        rtol=0,
        atol=1e-12,
    ) or not np.allclose(
        contribution_check[
            "tax_adjusted_before_trading_cost_return"
        ],
        contribution_check[
            "tax_adjusted_before_trading_cost_contribution"
        ],
        rtol=0,
        atol=1e-12,
    ):
        raise QueryDataError(
            "stored daily returns do not equal summed constituent "
            "contributions"
        )
    for _, mode_daily in daily.groupby("mode", sort=False):
        mode_daily = mode_daily.sort_values("date", kind="stable")
        expected_gross_index = (
            1.0 + mode_daily["gross_return"]
        ).cumprod()
        expected_tax_index = (
            1.0
            + mode_daily[
                "tax_adjusted_before_trading_cost_return"
            ]
        ).cumprod()
        if not np.allclose(
            mode_daily["gross_index"],
            expected_gross_index,
            rtol=0,
            atol=1e-12,
        ) or not np.allclose(
            mode_daily["tax_adjusted_before_trading_cost_index"],
            expected_tax_index,
            rtol=0,
            atol=1e-12,
        ):
            raise QueryDataError(
                "stored research indices do not compound their daily returns"
            )
    return daily, constituents


def run_constituents(
    payload: dict[str, Any],
    bundle: Bundle,
    args: argparse.Namespace,
) -> None:
    """Read manifest-verified stored calendar-time research observations."""

    if (
        str(bundle.manifest.get("analysis_schema_version"))
        != ANALYSIS_SCHEMA_VERSION
    ):
        raise QueryDataError(
            "constituents requires manifest analysis_schema_version "
            f"{ANALYSIS_SCHEMA_VERSION}"
        )
    daily_relative = "reports/research_daily.parquet"
    constituents_relative = "reports/research_constituents.parquet"
    daily = _load_hashed_report_parquet(bundle, daily_relative)
    constituents = _load_hashed_report_parquet(
        bundle, constituents_relative
    )
    daily, constituents = _validate_stored_research(daily, constituents)
    if args.mode != "both":
        daily = daily.loc[daily["mode"].eq(args.mode)]
        constituents = constituents.loc[
            constituents["mode"].eq(args.mode)
        ]
    requested_codes: list[str] = []
    for value in args.ts_code or []:
        requested_codes.extend(
            item.strip().upper()
            for item in str(value).split(",")
            if item.strip()
        )
    requested_codes = sorted(set(requested_codes))
    constituents["ts_code"] = (
        constituents["ts_code"].astype(str).str.upper()
    )
    if requested_codes:
        constituents = constituents.loc[
            constituents["ts_code"].isin(requested_codes)
        ]
    requested_events: list[str] = []
    for value in args.event_id or []:
        requested_events.extend(
            item.strip()
            for item in str(value).split(",")
            if item.strip()
        )
    requested_events = sorted(set(requested_events))
    if requested_events:
        constituents = constituents.loc[
            constituents["event_id"].astype(str).isin(requested_events)
        ]
    selected_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    if args.date is not None and args.end_date is not None:
        raise QueryDataError(
            "--date cannot be combined with --end-date"
        )
    if args.date is not None or (not args.start_date and not args.end_date):
        requested = args.date if args.date is not None else "latest"
        if str(requested).lower() == "latest":
            selected_date = (
                str(daily["date"].max()) if not daily.empty else None
            )
        else:
            selected_date = normalize_date(requested, allow_none=False)
        if selected_date is not None:
            daily = daily.loc[daily["date"].eq(selected_date)]
            constituents = constituents.loc[
                constituents["date"].eq(selected_date)
            ]
    else:
        start_date = (
            normalize_date(args.start_date, allow_none=False)
            if args.start_date
            else str(daily["date"].min())
            if not daily.empty
            else None
        )
        end_date = (
            normalize_date(args.end_date, allow_none=False)
            if args.end_date
            else str(daily["date"].max())
            if not daily.empty
            else None
        )
        if start_date and end_date and start_date > end_date:
            raise QueryDataError(
                "constituents start-date must not exceed end-date"
            )
        if start_date:
            daily = daily.loc[daily["date"].ge(start_date)]
            constituents = constituents.loc[
                constituents["date"].ge(start_date)
            ]
        if end_date:
            daily = daily.loc[daily["date"].le(end_date)]
            constituents = constituents.loc[
                constituents["date"].le(end_date)
            ]
    daily = daily.sort_values(["date", "mode"], kind="stable")
    constituents = constituents.sort_values(
        ["date", "mode", "ts_code", "event_id"], kind="stable"
    )
    filters = {
        "mode": args.mode,
        "date": (
            args.date
            if args.date is not None
            else None
            if args.start_date or args.end_date
            else "latest"
        ),
        "resolved_date": selected_date,
        "start_date": start_date,
        "end_date": end_date,
        "ts_code": requested_codes,
        "event_id": requested_events,
    }
    defaults = bundle.manifest.get("default_parameters", {})
    if not isinstance(defaults, Mapping):
        raise QueryDataError("manifest default_parameters is invalid")
    artifact_research = defaults.get("research", {})
    artifact_costs = defaults.get("costs", {})
    if not isinstance(artifact_research, Mapping) or not isinstance(
        artifact_costs, Mapping
    ):
        raise QueryDataError(
            "manifest research/cost assumptions are invalid"
        )
    payload["metadata"]["filters"] = filters
    payload["calendar_time_research"] = {
        "classification": (
            "descriptive_factor_style_calendar_time_aggregation"
        ),
        "is_portfolio_backtest": False,
        "is_self_financing_simulation": False,
        "manifest_hash_verified": True,
        "sources": {
            "daily": daily_relative,
            "constituents": constituents_relative,
        },
        "artifact_parameters": {
            "analysis_schema_version": bundle.manifest.get(
                "analysis_schema_version"
            ),
            "analysis_revision": bundle.manifest.get("analysis_revision"),
            "holding_days": defaults.get("holding_days"),
            "research": dict(artifact_research),
            "dividend_tax_short": artifact_costs.get(
                "dividend_tax_short"
            ),
            "dividend_tax_medium": artifact_costs.get(
                "dividend_tax_medium"
            ),
            "dividend_tax_long": artifact_costs.get(
                "dividend_tax_long"
            ),
            "dividend_tax_override": artifact_costs.get(
                "dividend_tax_override"
            ),
        },
        "calculation": {
            "event_weight": "min(0.05, 1 / N_t)",
            "no_slots_or_skips": True,
            "same_stock_overlaps_count_separately": True,
            "rebalancing_costs_modeled": False,
            "trading_costs_modeled": False,
        },
        "query": filters,
        "daily_scope": (
            "full selected-event universe for the requested dates/modes; "
            "ts-code and event-id filters apply only to constituent rows"
        ),
        "index_anchor": (
            "gross_index and tax_adjusted_before_trading_cost_index retain "
            "their stored full-history anchor of 1 immediately before the "
            "first published interval; date filtering does not rebase them"
        ),
        "daily_row_count": int(len(daily)),
        "constituent_row_count": int(len(constituents)),
        "daily": json_safe(daily.to_dict("records")),
        "constituents": json_safe(constituents.to_dict("records")),
    }
    if daily.empty:
        payload["metadata"]["status"] = "empty"
        payload["warnings"].append(
            "no stored calendar-time research dates matched the filters"
        )
    elif constituents.empty:
        payload["warnings"].append(
            "the requested research date/range has no matching constituents; "
            "daily zero-exposure observations remain available"
        )
    if requested_codes or requested_events:
        payload["warnings"].append(
            "ts-code/event-id filters narrow constituent rows only; daily "
            "research-index rows retain the full selected-event universe"
        )


def add_global_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data-dir", type=Path, default=PACKAGE_DIR)
    parser.add_argument("--pretty", action="store_true")
    parser.add_argument("--commission-bps", type=float)
    parser.add_argument("--buy-commission-bps", type=float)
    parser.add_argument("--sell-commission-bps", type=float)
    parser.add_argument("--slippage-bps", type=float)
    parser.add_argument("--buy-slippage-bps", type=float)
    parser.add_argument("--sell-slippage-bps", type=float)
    parser.add_argument("--stamp-duty-bps", type=float)
    parser.add_argument("--dividend-tax-rate", type=float)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    add_global_arguments(parser)
    subparsers = parser.add_subparsers(dest="command", required=True)

    opportunities = subparsers.add_parser(
        "opportunities", help="screen near-term research events"
    )
    opportunities.add_argument("--as-of-date", default="latest")
    opportunities.add_argument("--lookahead-days", type=int, default=10)
    opportunities.add_argument(
        "--mode", choices=("pre", "post", "both"), default="both"
    )
    opportunities.add_argument("--holding-days", type=int, default=5)
    opportunities.add_argument("--min-yield", type=float)
    opportunities.add_argument("--include-ineligible", action="store_true")

    stats = subparsers.add_parser("stats", help="historical event statistics")
    stats.add_argument("--mode", choices=("pre", "post", "both"), default="both")
    stats.add_argument("--holding-days", type=int, default=5)
    stats.add_argument("--start-date")
    stats.add_argument("--end-date")
    stats.add_argument("--min-yield", type=float)
    stats.add_argument("--include-ineligible", action="store_true")

    research = subparsers.add_parser(
        "research",
        help=(
            "dynamic-N factor-style calendar-time aggregation "
            "(not a portfolio backtest)"
        ),
    )
    research.add_argument(
        "--mode", choices=("pre", "post", "both"), default="both"
    )
    research.add_argument("--holding-days", type=int, default=5)
    research.add_argument("--start-date")
    research.add_argument("--end-date")
    research.add_argument("--min-yield", type=float)
    research.add_argument("--include-ineligible", action="store_true")
    research.add_argument(
        "--include-daily",
        action="store_true",
        help="include all descriptive daily research-index observations",
    )

    constituents = subparsers.add_parser(
        "constituents",
        help=(
            "read manifest-verified stored calendar-time research "
            "constituents"
        ),
    )
    constituents.add_argument(
        "--mode", choices=("pre", "post", "both"), default="both"
    )
    date_group = constituents.add_mutually_exclusive_group()
    date_group.add_argument(
        "--date",
        help="YYYYMMDD or latest; defaults to latest when no range is supplied",
    )
    date_group.add_argument("--start-date")
    constituents.add_argument("--end-date")
    constituents.add_argument(
        "--ts-code",
        action="append",
        help="stock code; repeat or pass comma-separated codes",
    )
    constituents.add_argument(
        "--event-id",
        action="append",
        help="event id; repeat or pass comma-separated ids",
    )
    return parser


def _emit(payload: Mapping[str, Any], *, pretty: bool) -> None:
    safe = json_safe(payload)
    print(
        json.dumps(
            safe,
            ensure_ascii=False,
            allow_nan=False,
            indent=2 if pretty else None,
            separators=None if pretty else (",", ":"),
        )
    )


def _error_payload(message: str, *, command: str | None = None) -> dict[str, Any]:
    return {
        "metadata": {
            "command": command,
            "status": "error",
        },
        "assumptions": {},
        "opportunities": [],
        "historical_event_stats": [],
        "calendar_time_research": {},
        "warnings": [message],
    }


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "opportunities" and args.lookahead_days < 1:
        raise QueryDataError("lookahead-days must be at least 1")
    if args.command == "constituents" and any(
        getattr(args, name, None) is not None
        for name in COST_OVERRIDE_ARGUMENTS
    ):
        raise QueryDataError(
            "constituents reads a frozen stored artifact; cost and dividend-tax "
            "overrides are forbidden because they would mislabel its build-time "
            "return assumptions"
        )
    bundle = load_bundle(args.data_dir)
    costs = _costs(args, bundle.manifest)
    payload = _base_payload(
        bundle, command=args.command, args=args, costs=costs
    )
    if args.command == "opportunities":
        run_opportunities(payload, bundle, args, costs)
    elif args.command == "stats":
        run_stats(payload, bundle, args, costs)
    elif args.command == "research":
        run_research(payload, bundle, args, costs)
    elif args.command == "constituents":
        run_constituents(payload, bundle, args)
    else:
        raise QueryDataError(f"unknown command: {args.command}")
    if tuple(payload) != TOP_LEVEL_KEYS:
        raise QueryDataError("internal output contract violation")
    _emit(payload, pretty=args.pretty)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except QueryDataError as exc:
        command = next(
            (
                item
                for item in sys.argv[1:]
                if item
                in {"opportunities", "stats", "research", "constituents"}
            ),
            None,
        )
        _emit(_error_payload(str(exc), command=command), pretty="--pretty" in sys.argv)
        raise SystemExit(3)
    except Exception as exc:
        command = next(
            (
                item
                for item in sys.argv[1:]
                if item
                in {"opportunities", "stats", "research", "constituents"}
            ),
            None,
        )
        _emit(
            _error_payload(f"unexpected error: {type(exc).__name__}: {exc}", command=command),
            pretty="--pretty" in sys.argv,
        )
        raise SystemExit(1)
