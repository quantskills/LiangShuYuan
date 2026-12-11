from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alpha_health_monitor.scripts.monitor import read_parquet, run, write_json, write_parquet


rows = [
    {
        "alpha_name": "demo_alpha",
        "version": "v1",
        "data_date": "2026-09-04",
        "asset_id": "000001.SZ",
        "factor_value": 0.12,
        "signal": "buy",
    },
    {
        "alpha_name": "demo_alpha",
        "version": "v1",
        "data_date": "2026-09-04",
        "asset_id": "600000.SH",
        "factor_value": 0.08,
        "signal": "hold",
    },
]

with tempfile.TemporaryDirectory(prefix=".demo-", dir=ROOT / "alpha_health_monitor") as directory:
    output = Path(directory) / "alpha-health.json"
    parquet_output = Path(directory) / "BUILD_database.parquet"
    report = run(
        rows,
        {
            "as_of": "2026-09-05",
            "checked_at": "2026-09-05T08:00:00Z",
            "expected_version": "v1",
            "expected_assets": ["000001.SZ", "600000.SH"],
            "baseline": {"mean": 0.10, "std": 0.05, "signal_count": 2},
        },
    )
    write_json(report, output)
    write_parquet(report, parquet_output)
    parquet_rows = read_parquet(parquet_output)
    if not parquet_rows:
        raise RuntimeError("demo Parquet read-back returned no rows")
    print(
        json.dumps(
            {
                "health_status": report["health_status"],
                "json": str(output),
                "parquet": str(parquet_output),
                "parquet_rows": len(parquet_rows),
            },
            ensure_ascii=False,
        )
    )
