"""标准库入口：PandaData 已授权历史 CSV 的可复算离线费后情景回测。"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from .offline import research_backtest
from .source_audit import SOURCE_INPUTS, audit, csv_rows
from .readiness import NEEDED


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, columns)
        writer.writeheader()
        writer.writerows(rows)


def execute(root: Path, out: Path, *, sectors: list[str], oos_start: str,
            initial_equity: float, placebos: int) -> dict:
    source = audit(root)
    serious = [issue for issue in source["issues"] if not issue.startswith("UNVERIFIED_SEMANTICS:")]
    if set(source["verified_paths"]) != set(SOURCE_INPUTS) or serious:
        raise ValueError("PandaData 本地文件/许可/长度结构未通过: " + "; ".join(serious))
    inputs = {}
    for name in SOURCE_INPUTS:
        inputs[name] = csv_rows(root / name, NEEDED[name])
    run = research_backtest(inputs["raw/future_daily.csv"], inputs["raw/dominant.csv"],
                            inputs["config/sector_membership.csv"], inputs["config/fees.csv"],
                            inputs["config/contract_rules.csv"], inputs["raw/future_min.csv"],
                            sectors=sectors, oos_start=oos_start, initial_equity=initial_equity,
                            placebos=placebos)
    out.mkdir(parents=True, exist_ok=True)
    ledger = run.pop("ledger")
    (out / "report.json").write_text(json.dumps(run, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    for branch, rows in ledger.items():
        _write_csv(out / f"ledger_{branch}.csv",
                   ["date", "equity_before", "equity_after", "net_pnl", "fee", "slippage",
                    "old_positions", "desired_positions", "actual_positions", "rejected"],
                   [{"date": row.date, "equity_before": row.equity_before,
                     "equity_after": row.equity_after, "net_pnl": row.net_pnl, "fee": row.fee,
                     "slippage": row.slippage, "old_positions": json.dumps(row.old_positions, sort_keys=True),
                     "desired_positions": json.dumps(row.desired_positions, sort_keys=True),
                     "actual_positions": json.dumps(row.actual_positions, sort_keys=True),
                     "rejected": row.rejected or ""} for row in rows])
    _write_csv(out / "placebo_returns.csv", ["replicate", "total_return"],
               [{"replicate": i, "total_return": x} for i, x in enumerate(run["placebo_total_returns"])])
    return run


def main() -> int:
    parser = argparse.ArgumentParser(description="离线商品板块轮动：PandaData 授权 CSV 有效时输出条件性研究情景，非交易建议")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, default=Path("results"))
    parser.add_argument("--sectors", nargs="+", required=True, help="预冻结至少三个历史板块名称")
    parser.add_argument("--oos-start", required=True, help="OOS 首个交易日 YYYYMMDD")
    parser.add_argument("--initial-equity", type=float, default=10_000_000)
    parser.add_argument("--placebos", type=int, default=1000)
    args = parser.parse_args()
    try:
        run = execute(args.project, args.out, sectors=args.sectors, oos_start=args.oos_start,
                      initial_equity=args.initial_equity, placebos=args.placebos)
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
        print(f"INPUT_REJECTED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"classification": run["classification"], "metrics": run["metrics"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
