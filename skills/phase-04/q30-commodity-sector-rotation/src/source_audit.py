"""核验已落盘 PandaData 完整授权 CSV 导出的哈希、完整性和最低历史长度。

此模块不能认证 PandaData 元数据的点时含义，不能自证历史费表的真实性。
绝不把 evidence/ 中的网关预览转录当作 raw/ 的原始输出。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import datetime
from math import isfinite
from pathlib import Path

RAW = ("raw/future_daily.csv", "raw/dominant.csv", "raw/future_min.csv")
SOURCE_INPUTS = RAW + ("config/sector_membership.csv", "config/fees.csv", "config/contract_rules.csv")
MANIFEST_FIELDS = {"local_path", "vendor", "method", "params_json", "row_count", "sha256", "license_scope"}
DAILY_FIELDS = {"symbol", "date", "day_session_open", "settlement", "pre_settlement", "volume", "open_interest", "limit_up", "limit_down"}
DOMINANT_FIELDS = {"date", "underlying_symbol", "symbol", "available_at", "source_id"}
MIN_FIELDS = {"symbol", "trading_date", "datetime", "volume"}
SECTOR_FIELDS = {"underlying_symbol", "exchange", "sector", "effective_from", "effective_to", "available_at", "source_id"}
FEE_FIELDS = {"symbol_or_underlying", "effective_from", "effective_to", "available_at", "fee_open", "fee_close", "fee_close_today", "fee_unit", "tick_size", "source_id"}
RULE_FIELDS = {"symbol_or_underlying", "effective_from", "effective_to", "available_at", "contract_multiplier", "margin_rate", "source_id"}


def csv_rows(path: Path, required: set[str]) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = required - set(reader.fieldnames or ())
        if len(reader.fieldnames or ()) != len(set(reader.fieldnames or ())):
            raise ValueError("CSV 重复列名")
        if missing:
            raise ValueError(f"缺列 {sorted(missing)}")
        rows = list(reader)
    if not rows or any(None in r or not all(r.get(k) for k in required) for r in rows):
        raise ValueError("空 CSV 或必要字段存在空值/多余列")
    return rows


def valid_day(s: str) -> bool:
    try:
        return datetime.strptime(s, "%Y%m%d").strftime("%Y%m%d") == s
    except (ValueError, TypeError):
        return False


def inspect_market(daily: list[dict[str, str]], dominant: list[dict[str, str]],
                   *, min_signal_days: int = 60, min_oos_days: int = 252) -> dict:
    """不跨合约拼价；仅检查候选历史长度、唯一键和主力实际合约覆盖。"""
    if min_signal_days < 20 or min_oos_days < 1:
        raise ValueError("信号暖机/样本外日数门槛非法")
    issues: list[str] = []
    seen = set()
    for i, row in enumerate(daily, 1):
        key = (row.get("symbol"), row.get("date"))
        if key in seen:
            issues.append(f"DUPLICATE_DAILY: {key}")
        seen.add(key)
        if not valid_day(row.get("date", "")):
            issues.append(f"DATE_DAILY: row {i}")
        try:
            for name in ("day_session_open", "settlement", "pre_settlement", "limit_up", "limit_down"):
                value = float(row[name])
                if not isfinite(value) or value <= 0: raise ValueError(name)
            for name in ("volume", "open_interest"):
                value = float(row[name])
                if not isfinite(value) or value < 0: raise ValueError(name)
            if not float(row["limit_down"]) <= float(row["settlement"]) <= float(row["limit_up"]):
                raise ValueError("settlement outside daily limits")
            if not float(row["limit_down"]) <= float(row["day_session_open"]) <= float(row["limit_up"]):
                raise ValueError("day_session_open outside daily limits")
        except (KeyError, ValueError, TypeError, OverflowError) as e:
            issues.append(f"BAD_DAILY: row {i}: {e}")
    days = sorted({r.get("date") for r in daily if valid_day(r.get("date", ""))})
    required = 1 + min_signal_days + min_oos_days  # 60 日收益需要 61 个结算观测
    if len(days) < required:
        issues.append(f"INSUFFICIENT_DAYS: {len(days)} unique days < {required} (price anchor+signal+OOS lower bound)")
    dominant_keys = set()
    missing = []
    for i, row in enumerate(dominant, 1):
        key = (row.get("underlying_symbol"), row.get("date"))
        if key in dominant_keys:
            issues.append(f"DUPLICATE_DOMINANT: {key}")
        dominant_keys.add(key)
        if not valid_day(row.get("date", "")):
            issues.append(f"DATE_DOMINANT: row {i}")
        if (row.get("symbol"), row.get("date")) not in seen:
            missing.append((row.get("symbol"), row.get("date")))
    if missing:
        issues.append(f"MISSING_DOMINANT_CONTRACT_DAILY: {len(missing)}; first {missing[:3]}")
    return {"daily_rows": len(daily), "dominant_rows": len(dominant),
            "unique_days": len(days), "issues": issues}


def inspect_reference_records(rows: list[dict[str, str]], kind: str) -> list[str]:
    """只检查内部有效期/数值冲突；不能认证这些版本确由 PandaData 当时发布。"""
    issues: list[str] = []
    spans: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for i, row in enumerate(rows, 1):
        start, end, available = (row.get(k, "") for k in
                                 ("effective_from", "effective_to", "available_at"))
        if not all(map(valid_day, (start, end, available))) or start >= end:
            issues.append(f"BAD_EFFECTIVE_DATE: {kind} row {i}")
            continue
        symbol = row.get("underlying_symbol") if kind == "sector" else row.get("symbol_or_underlying")
        key = (row.get("exchange", "") if kind == "sector" else "", symbol or "")
        spans.setdefault(key, []).append((start, end))
        if kind in ("fee", "rule"):
            numeric = ("fee_open", "fee_close", "fee_close_today", "tick_size") if kind == "fee" else ("contract_multiplier", "margin_rate")
            try:
                values = [float(row[k]) for k in numeric]
                if not all(isfinite(x) and x >= 0 for x in values): raise ValueError("nonfinite/negative")
                if kind == "fee" and (values[-1] == 0 or row["fee_unit"] not in ("per_lot", "notional_rate")):
                    raise ValueError("tick_size/fee_unit")
                if kind == "rule" and (values[0] == 0 or not 0 < values[1] <= 1):
                    raise ValueError("contract_multiplier/margin_rate")
            except (KeyError, ValueError) as e:
                issues.append(f"BAD_RULE_VALUE: {kind} row {i}: {e}")
    for key, intervals in spans.items():
        ordered = sorted(intervals)
        if any(a[1] > b[0] for a, b in zip(ordered, ordered[1:])):
            issues.append(f"OVERLAPPING_VERSIONS: {kind} {key}")
    return issues


def method_matches_dataset(name: str, method: str) -> bool:
    """即使元数据声明为 PandaData，也不接受股票/期权接口充当期货历史表。"""
    if name == RAW[0]:
        return method == "get_future_daily"
    if name == RAW[1]:
        return method == "get_future_dominant"
    if name == RAW[2]:
        return method == "get_future_min"
    if not name.startswith("config/") or not method.startswith("get_future_"):
        return False
    # 此类方法文档没有期货历史手续费或历史板块有效期，不能单凭表名捏造。
    if name.endswith("fees.csv") and method in {"get_future_daily", "get_future_detail", "get_future_detail_all", "get_future_dominant"}:
        return False
    if name.endswith("sector_membership.csv") and method in {"get_future_detail", "get_future_detail_all", "get_future_daily"}:
        return False
    return True


def audit(root: Path) -> dict:
    """仅认可 raw/config 中被逐字节哈希并登记的许可 CSV；缺文件直接失败。"""
    issues: list[str] = []
    verified: list[str] = []
    path = root / "raw/manifest.csv"
    if not path.is_file():
        return {"source_ready": False, "verified_paths": [],
                "issues": ["MISSING: raw/manifest.csv", *[f"MISSING: {s}" for s in SOURCE_INPUTS if not (root / s).is_file()]]}
    try:
        manifest = csv_rows(path, MANIFEST_FIELDS)
    except (OSError, UnicodeError, ValueError) as e:
        return {"source_ready": False, "verified_paths": [], "issues": [f"INVALID_MANIFEST: {e}"]}
    entries = Counter(row["local_path"] for row in manifest)
    if any(n != 1 for n in entries.values()):
        issues.append("DUPLICATE_MANIFEST_PATH")
    for name in SOURCE_INPUTS:
        if name not in entries:
            issues.append(f"UNLISTED: {name}")
    for row in manifest:
        name = row["local_path"].replace("\\", "/")
        if name not in SOURCE_INPUTS or row["local_path"] != name:
            issues.append(f"UNTRUSTED_PATH: {row['local_path']}")
            continue
        if (row["vendor"] != "pandadata" or not row["license_scope"].strip()
                or "preview" in row["license_scope"].lower()):
            issues.append(f"VENDOR_OR_LICENSE: {name} (preview is not complete licensed export)")
            continue
        if not method_matches_dataset(name, row["method"]):
            issues.append(f"METHOD: {name}")
            continue
        try:
            if not isinstance(json.loads(row["params_json"]), dict):
                raise ValueError("params_json must be object")
            declared_rows = int(row["row_count"])
            if declared_rows <= 0: raise ValueError("row_count must be positive")
            local = root / name
            digest = hashlib.sha256(local.read_bytes()).hexdigest()
            if digest != row["sha256"].lower(): raise ValueError("local SHA256 mismatch")
            required = (DAILY_FIELDS if name == RAW[0] else DOMINANT_FIELDS if name == RAW[1]
                        else MIN_FIELDS if name == RAW[2] else SECTOR_FIELDS if name.endswith("sector_membership.csv")
                        else FEE_FIELDS if name.endswith("fees.csv") else RULE_FIELDS)
            parsed = csv_rows(local, required)
            if declared_rows != len(parsed): raise ValueError(f"row_count {declared_rows} != {len(parsed)}")
            kind = "sector" if name.endswith("sector_membership.csv") else "fee" if name.endswith("fees.csv") else "rule" if name.endswith("contract_rules.csv") else None
            if kind:
                defects = inspect_reference_records(parsed, kind)
                if defects: raise ValueError("; ".join(defects))
            verified.append(name)
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as e:
            issues.append(f"BAD_SOURCE: {name}: {e}")
    if all(name in verified for name in RAW):
        market = inspect_market(csv_rows(root / RAW[0], DAILY_FIELDS),
                                csv_rows(root / RAW[1], DOMINANT_FIELDS))
        issues.extend(market["issues"])
    else:
        market = None
    # 即使哈希、样本量全部正确，也不能证明历史公告时点及 PIT 费率。
    if not issues:
        issues.append("UNVERIFIED_SEMANTICS: 须另行审计历史板块/主力发布、期货费用与规则的点时语义")
    return {"source_ready": False, "verified_paths": verified,
            "market_coverage": market, "issues": issues}


def main() -> int:
    parser = argparse.ArgumentParser(description="PandaData 原始文件字节与最低日线覆盖核验")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = audit(args.project)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8")
    print(text, end="")
    return 2 if result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
