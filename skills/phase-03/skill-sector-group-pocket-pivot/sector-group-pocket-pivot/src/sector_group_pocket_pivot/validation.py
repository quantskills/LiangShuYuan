"""Deterministic, network-free validation for the published scan contract."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from jsonschema import validate

from .config import load_config
from .pipeline import run_scan
from .reporting import build_sector_summary, render_markdown

_ROOT = Path(__file__).parents[2]
_CONFIG = _ROOT / "config" / "defaults.yml"
_SCHEMA = _ROOT / "references" / "output.schema.json"
_GOLDEN = _ROOT / "tests" / "golden"
_DATE = "20260812"
_CHECK_NAMES = ("config", "fixture_pipeline", "schema", "causality", "golden_hashes")


@dataclass(frozen=True)
class ValidationResult:
    passed: bool
    checks: dict[str, bool]
    artifacts: dict[str, bytes]


def _bars() -> tuple[pd.DataFrame, pd.DataFrame]:
    dates = pd.bdate_range("2026-01-01", _DATE)
    sectors = {f"S{i:02d}": "801730" for i in range(8)}
    sectors.update({f"O{i:02d}": "801740" for i in range(12)})
    raw: list[dict[str, object]] = []
    adjusted: list[dict[str, object]] = []
    for symbol in sectors:
        is_signal = symbol in {"S00", "S01", "S02"}
        for position, date in enumerate(dates):
            close = 100.0 if position % 2 == 0 else 100.1
            if date == dates[-1] and is_signal:
                close = 102.5
            open_ = 100.0 if date == dates[-1] and is_signal else 100.2
            high = close + 0.2
            low = 99.6 if not is_signal or date != dates[-1] else 100.0
            volume = 130.0 if date == dates[-1] and is_signal else 100.0
            row = {
                "date": date,
                "symbol": symbol,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
            }
            adjusted.append(row)
            raw.append(
                {
                    **row,
                    "pre_close": 100.0,
                    "volume": volume,
                    "amount": 50_000_000.0,
                    "trade_status": 0,
                    "limit_up": 120.0,
                    "limit_down": 80.0,
                }
            )
    return pd.DataFrame(raw), pd.DataFrame(adjusted)


class _OfflineGateway:
    def scan_inputs(self, analysis_date: str) -> dict[str, pd.DataFrame]:
        raw, adjusted = _bars()
        symbols = sorted(raw["symbol"].unique())
        memberships = [
            {
                "stock_symbol": symbol,
                "l2_code": code,
                "l2_name": "Sector " + code,
                "in_date": "2020-01-01",
                "out_date": None,
            }
            for symbol, code in {
                **{f"S{i:02d}": "801730" for i in range(8)},
                **{f"O{i:02d}": "801740" for i in range(12)},
            }.items()
        ]
        return {
            "calendar": pd.DataFrame(
                {
                    "nature_date": pd.bdate_range("2026-01-01", analysis_date),
                    "is_trade": True,
                }
            ),
            "trade_list": pd.DataFrame({"date": analysis_date, "symbol": symbols}),
            "details": pd.DataFrame(
                {"symbol": symbols, "listed_date": "2020-01-01", "de_listed_date": None}
            ),
            "status_changes": pd.DataFrame(),
            "raw_bars": raw,
            "adjusted_bars": adjusted,
            "memberships": pd.DataFrame(memberships),
        }


def _canonical_json(value: object) -> bytes:
    return (
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
        )
        + "\n"
    ).encode("utf-8")


def _artifacts() -> dict[str, bytes]:
    config = load_config(_CONFIG)
    result = run_scan(_DATE, gateway=_OfflineGateway(), config=config)
    summary = build_sector_summary(result)
    return {
        "sector_summary.json": _canonical_json(summary),
        "report.md": render_markdown(summary).encode("utf-8"),
    }


def _fixture_pipeline_check() -> bool:
    config = load_config(_CONFIG)
    result = run_scan(_DATE, gateway=_OfflineGateway(), config=config)
    sector = next(item for item in result.sectors if item.sector_code == "801730")
    return sector.state.value == "DAILY_GROUP_RESONANCE" and sector.pocket_pivot_count == 3


def _schema_check(artifacts: dict[str, bytes]) -> bool:
    summary = json.loads(artifacts["sector_summary.json"])
    validate(summary, json.loads(_SCHEMA.read_text(encoding="utf-8")))
    return True


def _causality_check() -> bool:
    config = load_config(_CONFIG)
    baseline = _OfflineGateway().scan_inputs(_DATE)
    future = {name: frame.copy() for name, frame in baseline.items()}
    future_dates = pd.bdate_range("2026-08-13", "2026-08-14")
    future["calendar"] = pd.concat(
        [future["calendar"], pd.DataFrame({"nature_date": future_dates, "is_trade": True})],
        ignore_index=True,
    )
    for name in ("raw_bars", "adjusted_bars"):
        extra = future[name].loc[future[name]["date"].eq(pd.Timestamp(_DATE))].copy()
        extra["date"] = future_dates[0]
        future[name] = pd.concat([future[name], extra], ignore_index=True)

    class _FutureGateway(_OfflineGateway):
        def scan_inputs(self, analysis_date: str) -> dict[str, pd.DataFrame]:
            return future

    first = build_sector_summary(run_scan(_DATE, gateway=_OfflineGateway(), config=config))
    second = build_sector_summary(run_scan(_DATE, gateway=_FutureGateway(), config=config))
    return _canonical_json(first) == _canonical_json(second)


def _golden_hash_check(artifacts: dict[str, bytes]) -> bool:
    hashes = json.loads((_GOLDEN / "hashes.json").read_text(encoding="utf-8"))
    for name, payload in artifacts.items():
        if payload != (_GOLDEN / name).read_bytes():
            return False
        if hashes.get(name) != hashlib.sha256(payload).hexdigest():
            return False
    return set(hashes) == set(artifacts)


def validate_offline() -> ValidationResult:
    """Run all named checks without credentials, network, or wall-clock data."""
    checks = {name: False for name in _CHECK_NAMES}

    def run_check(check: Callable[[], object]) -> bool:
        try:
            return bool(check())
        except Exception:  # noqa: BLE001 - validation must report, never abort.
            return False

    # Keep this independent from artifact generation so a broken artifact or fixture
    # cannot hide whether the configuration itself is valid.
    checks["config"] = run_check(lambda: load_config(_CONFIG) is not None)
    checks["fixture_pipeline"] = run_check(_fixture_pipeline_check)
    try:
        artifacts = _artifacts()
    except Exception:  # noqa: BLE001 - artifact failures become failed checks.
        artifacts = {}
    if artifacts:
        checks["schema"] = run_check(lambda: _schema_check(artifacts))
        checks["golden_hashes"] = run_check(lambda: _golden_hash_check(artifacts))
    checks["causality"] = run_check(_causality_check)
    return ValidationResult(passed=all(checks.values()), checks=checks, artifacts=artifacts)


def main() -> int:
    result = validate_offline()
    for name, passed in result.checks.items():
        print(f"{name}: {'PASS' if passed else 'FAIL'}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
