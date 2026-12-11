"""正式研究前的 fail-closed 输入闸门；无授权数据时只生成阻断报告。"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

NEEDED = {
    "config/sector_membership.csv": {"underlying_symbol", "exchange", "sector", "effective_from", "effective_to", "available_at", "source_id"},
    "config/fees.csv": {"symbol_or_underlying", "effective_from", "effective_to", "available_at", "fee_open", "fee_close", "fee_close_today", "fee_unit", "tick_size", "source_id"},
    "config/contract_rules.csv": {"symbol_or_underlying", "effective_from", "effective_to", "available_at", "contract_multiplier", "margin_rate", "source_id"},
    "raw/future_daily.csv": {"symbol", "date", "settlement", "pre_settlement", "day_session_open", "volume", "open_interest", "limit_up", "limit_down"},
    "raw/dominant.csv": {"date", "underlying_symbol", "symbol", "available_at", "source_id"},
    "raw/future_min.csv": {"symbol", "trading_date", "datetime", "volume"},
    "raw/manifest.csv": {"local_path", "vendor", "method", "params_json", "row_count", "sha256", "license_scope"},
}


def check(root: Path) -> dict:
    issues = []
    for name, required in NEEDED.items():
        path = root / name
        if not path.is_file():
            issues.append(f"MISSING: {name}")
            continue
        try:
            if path.suffix == ".csv":
                with path.open("r", encoding="utf-8-sig", newline="") as f:
                    reader = csv.DictReader(f)
                    absent = required - set(reader.fieldnames or [])
                    if absent:
                        issues.append(f"SCHEMA: {name}: {sorted(absent)}")
                    rows = list(reader)
                if not rows:
                    issues.append(f"EMPTY: {name}")
                if name == "raw/manifest.csv" and any(row.get("vendor") != "pandadata" for row in rows):
                    issues.append("VENDOR: raw/manifest.csv 仅允许 PandaData")
                if name == "config/fees.csv" and any(not row.get(k) for row in rows for k in
                                                  ("fee_open", "fee_close", "fee_close_today", "tick_size", "source_id")):
                    issues.append("FEE: 禁止用空值替代点时手续费或期货 tick_size")
        except (ValueError, OSError, UnicodeError) as exc:
            issues.append(f"INVALID: {name}: {type(exc).__name__}: {exc}")
    # 文件存在且非空仍无法证明历史覆盖、有效期、许可或公开时点。
    if not issues:
        issues.append("UNVERIFIED: 必须另行校验历史成分、费用有效期、原始哈希、三板块各三品种及252日 OOS；不得自动认证数据")
    return {"ready_for_formal_backtest": False, "issues": issues,
            "interpretation": "静态前置校验；不存在自动认证的正式策略绩效"}


def main() -> int:
    parser = argparse.ArgumentParser(description="独立离线回测的数据源证据闸门")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = check(args.project)
    body = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(body, encoding="utf-8")
    print(body, end="")
    return 2 if result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
