"""Small build/demo entrypoint for the alpha health monitor package."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

if __package__ in (None, ""):
    _ROOT = Path(__file__).resolve().parents[2]
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))

from alpha_health_monitor.scripts.monitor import (  # noqa: E402
    read_parquet,
    run,
    validate_input,
    write_json,
    write_parquet,
)


PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def build(
    rows: list[dict[str, Any]],
    config: Mapping[str, Any] | None = None,
    *,
    json_path: str | Path | None = None,
    parquet_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run the standard monitor and optionally write both output formats."""
    report = run(rows, config)
    if json_path is not None:
        write_json(report, json_path)
    if parquet_path is not None:
        write_parquet(report, parquet_path)
        if not Path(parquet_path).exists():
            raise RuntimeError("Parquet output was not created")
        # Force a real read-back so a false-success writer cannot pass the demo.
        if not isinstance(read_parquet(parquet_path), list):
            raise RuntimeError("Parquet output could not be read back")
    return report


def _demo_rows() -> list[dict[str, Any]]:
    return [
        {
            "alpha_name": "build_demo_alpha",
            "version": "v1",
            "data_date": "2026-09-12",
            "asset_id": "000001.SZ",
            "factor_value": 0.12,
            "signal": "buy",
        },
        {
            "alpha_name": "build_demo_alpha",
            "version": "v1",
            "data_date": "2026-09-12",
            "asset_id": "600000.SH",
            "factor_value": 0.08,
            "signal": "sell",
        },
    ]


def _run_demo() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=".build-demo-", dir=PACKAGE_ROOT) as directory:
        output_dir = Path(directory)
        report = build(
            _demo_rows(),
            {"as_of": "2026-09-12", "checked_at": "2026-09-12T08:00:00Z", "max_age_days": 1},
            json_path=output_dir / "health.json",
            parquet_path=output_dir / "BUILD_database.parquet",
        )
        return {
            "health_status": report["health_status"],
            "temporary": True,
            "parquet_rows": len(read_parquet(output_dir / "BUILD_database.parquet")),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the monitor build smoke demo")
    parser.add_argument("--input-json", type=Path, help="optional JSON list of standard monitor rows")
    parser.add_argument("--config-json", type=Path, help="optional monitor config JSON object")
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--parquet-out", type=Path)
    args = parser.parse_args(argv)
    if args.input_json is None:
        print(json.dumps(_run_demo(), ensure_ascii=False, sort_keys=True))
        return 0
    rows = json.loads(args.input_json.read_text(encoding="utf-8"))
    config = json.loads(args.config_json.read_text(encoding="utf-8")) if args.config_json else None
    report = build(rows, config, json_path=args.json_out, parquet_path=args.parquet_out)
    print(json.dumps({"health_status": report["health_status"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["build", "main", "run", "validate_input"]
