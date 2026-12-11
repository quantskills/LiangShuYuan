#!/usr/bin/env python3
"""Convert a complete Panda litigation query envelope into candidate-only events."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCHEMA = ROOT / "references" / "panda_candidate_schema.json"
EXPECTED_ENDPOINT = "/stock/getStockLitigationArbitrationData"
SCHEMA_VERSION = "1.0.0"

LAWSUIT_TYPE_LABELS = {
    "CI": "民事诉讼",
    "AD": "行政诉讼",
    "CR": "刑事诉讼",
    "AR": "仲裁",
}

DOCKET_PATTERN = re.compile(
    r"(?:[<《]?[(（]\d{4}[)）][^\s，,。；;：:\n<>《》]{1,48}?号[>》]?)"
)
PARTY_SPLIT_PATTERN = re.compile(r"[,，;；\n]+")


class CandidateError(ValueError):
    """Raised when a query envelope cannot be safely converted."""


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "nan", "null"}:
        return None
    return text


def _normalize_date(value: Any, field: str, warnings: list[str]) -> str | None:
    text = _clean_text(value)
    if text is None:
        return None
    compact = text.replace("-", "")
    if len(compact) != 8 or not compact.isdigit():
        warnings.append(f"{field}: unsupported date value {text!r}")
        return None
    try:
        return datetime.strptime(compact, "%Y%m%d").date().isoformat()
    except ValueError:
        warnings.append(f"{field}: invalid calendar date {text!r}")
        return None


def _normalize_amount(value: Any, warnings: list[str]) -> int | float | None:
    if value is None or isinstance(value, bool):
        if isinstance(value, bool):
            warnings.append("involved_amount: boolean is not a valid amount")
        return None
    try:
        if isinstance(value, str):
            value = value.replace(",", "").strip()
            if not value:
                return None
        number = float(value)
    except (TypeError, ValueError):
        warnings.append(f"involved_amount: unsupported value {value!r}")
        return None
    if not math.isfinite(number) or number < 0:
        warnings.append(f"involved_amount: invalid non-finite or negative value {value!r}")
        return None
    return int(number) if number.is_integer() else number


def _normalize_appeal_flag(value: Any, warnings: list[str]) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        warnings.append("is_appeal_flg: boolean is not a valid appeal flag")
        return None
    text = _clean_text(value)
    if text in {"0", "1", "2"}:
        return int(text)
    warnings.append(f"is_appeal_flg: unsupported value {text!r}")
    return None


def _split_parties(value: Any) -> list[str]:
    text = _clean_text(value)
    if text is None:
        return []
    result: list[str] = []
    seen: set[str] = set()
    for part in PARTY_SPLIT_PATTERN.split(text):
        party = part.strip()
        if party and party not in seen:
            seen.add(party)
            result.append(party)
    return result


def _extract_dockets(record: dict[str, Any]) -> list[str]:
    fields = (
        "case_summary",
        "case_intro",
        "case_progress",
        "judgment_content",
        "remark",
    )
    combined = "\n".join(filter(None, (_clean_text(record.get(field)) for field in fields)))
    result: list[str] = []
    seen: set[str] = set()
    for match in DOCKET_PATTERN.findall(combined):
        docket = match.strip("<>《》")
        if docket not in seen:
            seen.add(docket)
            result.append(docket)
    return result


def _candidate_id(record: dict[str, Any], occurrence: int) -> str:
    canonical = json.dumps(
        record,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
    suffix = "" if occurrence == 1 else f"-{occurrence}"
    return f"panda-{digest}{suffix}"


def _normalize_record(record: dict[str, Any], occurrence: int) -> dict[str, Any]:
    warnings: list[str] = []
    lawsuit_code = _clean_text(record.get("lawsuit_type"))
    if lawsuit_code is not None:
        lawsuit_code = lawsuit_code.upper()
    if lawsuit_code not in LAWSUIT_TYPE_LABELS:
        if lawsuit_code is not None:
            warnings.append(f"lawsuit_type: unsupported code {lawsuit_code!r}")
        lawsuit_label = None
    else:
        lawsuit_label = LAWSUIT_TYPE_LABELS[lawsuit_code]

    return {
        "candidate_id": _candidate_id(record, occurrence),
        "verification_status": "candidate-only",
        "official_source_required": True,
        "symbol": _clean_text(record.get("symbol")),
        "name": _clean_text(record.get("name")),
        "info_date": _normalize_date(record.get("info_date"), "info_date", warnings),
        "filing_date": _normalize_date(record.get("filing_date"), "filing_date", warnings),
        "lawsuit_type": {"code": lawsuit_code, "label": lawsuit_label},
        "docket_numbers": _extract_dockets(record),
        "case_summary": _clean_text(record.get("case_summary")),
        "case_intro": _clean_text(record.get("case_intro")),
        "case_progress": _clean_text(record.get("case_progress")),
        "forums": {
            "first_court": _clean_text(record.get("first_court")),
            "second_court": _clean_text(record.get("second_court")),
        },
        "parties": {
            "plaintiffs": _split_parties(record.get("plaintiff")),
            "defendants": _split_parties(record.get("defendant")),
        },
        "financial_exposure": {
            "amount": _normalize_amount(record.get("involved_amount"), warnings),
            "currency": _clean_text(record.get("currency_code")),
        },
        "appeal": {
            "flag": _normalize_appeal_flag(record.get("is_appeal_flg"), warnings),
            "appellant_type": _clean_text(record.get("appellant_type")),
            "first_judgment_date": _normalize_date(
                record.get("first_judgment_date"), "first_judgment_date", warnings
            ),
            "second_judgment_date": _normalize_date(
                record.get("second_judgment_date"), "second_judgment_date", warnings
            ),
        },
        "judgment_content": _clean_text(record.get("judgment_content")),
        "remark": _clean_text(record.get("remark")),
        "suggested_verification_routes": [
            "exchange-disclosure",
            "issuer-disclosure",
            "court-or-arbitration-record",
        ],
        "normalization_warnings": warnings,
        "raw_record": record,
    }


def prepare_candidates(
    envelope: dict[str, Any],
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Convert a full adapter envelope without promoting records to cases."""
    if not isinstance(envelope, dict):
        raise CandidateError("输入必须是 Panda 查询信封 JSON 对象。")
    if envelope.get("endpoint") != EXPECTED_ENDPOINT:
        raise CandidateError(
            f"输入端点不匹配；必须为 {EXPECTED_ENDPOINT}，不会转换其他接口。"
        )
    if envelope.get("truncated") is True:
        raise CandidateError("输入信封已截断；请使用 --output 保存完整查询结果后再转换。")
    records = envelope.get("records")
    if not isinstance(records, list):
        raise CandidateError("输入信封缺少 records 数组。")
    if any(not isinstance(record, dict) for record in records):
        raise CandidateError("records 中的每一项都必须是 JSON 对象。")
    row_count = envelope.get("row_count")
    if not isinstance(row_count, int) or row_count < 0:
        raise CandidateError("输入信封 row_count 必须是非负整数。")
    if row_count != len(records):
        raise CandidateError(
            "输入信封并非完整结果：row_count 与 records 数量不一致。"
        )

    seen_hashes: dict[str, int] = {}
    candidates: list[dict[str, Any]] = []
    for record in records:
        canonical = json.dumps(
            record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        seen_hashes[digest] = seen_hashes.get(digest, 0) + 1
        candidates.append(_normalize_record(record, seen_hashes[digest]))

    if generated_at is None:
        generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "panda-litigation-candidates",
        "generated_at": generated_at,
        "source": {
            "provider": "Panda Data",
            "endpoint": envelope.get("endpoint"),
            "sdk_version": envelope.get("sdk_version"),
            "compatibility_status": envelope.get("compatibility_status"),
            "resolution_source": envelope.get("resolution_source"),
        },
        "query": envelope.get("query", {}),
        "input_status": {
            "result_status": envelope.get("result_status"),
            "schema_status": envelope.get("schema_status"),
            "missing_expected_columns": envelope.get("missing_expected_columns", []),
            "extra_columns": envelope.get("extra_columns", []),
        },
        "candidate_count": len(candidates),
        "candidates": candidates,
        "limitations": [
            "Panda records do not include a per-record official source URL.",
            "Every record is a candidate lead and cannot enter cases[] or scoring until an official source is opened and verified.",
            "Rows are not merged automatically, even when they may describe the same matter.",
        ],
    }


def validate_candidates(bundle: dict[str, Any], schema_path: Path = DEFAULT_SCHEMA) -> None:
    try:
        import jsonschema
    except ModuleNotFoundError as exc:
        raise CandidateError("缺少 jsonschema，无法验证 Panda 候选输出。") from exc
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CandidateError(f"无法读取候选 schema: {schema_path}") from exc
    try:
        jsonschema.validate(bundle, schema)
    except jsonschema.ValidationError as exc:
        raise CandidateError(f"候选输出未通过 schema 校验: {exc.message}") from exc


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Convert a complete Panda litigation query envelope into candidate-only events."
    )
    parser.add_argument("--input", required=True, type=Path, help="完整 Panda 查询信封 JSON")
    parser.add_argument("--output", type=Path, help="候选 JSON 输出路径；省略时写入标准输出")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA, help="候选 JSON Schema")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        envelope = json.loads(args.input.read_text(encoding="utf-8"))
        bundle = prepare_candidates(envelope)
        validate_candidates(bundle, args.schema)
        rendered = json.dumps(bundle, ensure_ascii=False, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
            print(f"已保存候选事件: {args.output} ({bundle['candidate_count']} 条)")
        else:
            print(rendered)
        return 0
    except (OSError, json.JSONDecodeError, CandidateError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
