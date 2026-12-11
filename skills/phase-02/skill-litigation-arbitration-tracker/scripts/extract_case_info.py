from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any


class ExtractionError(ValueError):
    """Invalid extraction input."""


DATE_PATTERNS = (
    re.compile(r"\b(?P<y>\d{4})[-/](?P<m>\d{1,2})[-/](?P<d>\d{1,2})\b"),
    re.compile(r"(?P<y>\d{4})年(?P<m>\d{1,2})月(?P<d>\d{1,2})日"),
    re.compile(r"\b(?P<y>\d{4})(?P<m>\d{2})(?P<d>\d{2})\b"),
    re.compile(
        r"\b(?P<month>January|February|March|April|May|June|July|August|September|October|November|December)\s+"
        r"(?P<d>\d{1,2})(?:st|nd|rd|th)?(?:,)?\s+(?P<y>\d{4})\b",
        re.IGNORECASE,
    ),
)
MONTHS = {
    name.lower(): number for number, name in enumerate(
        ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"),
        start=1,
    )
}
MONEY_PATTERN = re.compile(
    r"(?P<prefix>US\$|HK\$|[$€£]|USD|CNY|RMB|HKD|EUR|GBP|人民币|美元|港元)?\s*"
    r"(?P<number>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*"
    r"(?P<unit>billion|million|thousand|bn|mn|亿元|亿|万元|万|元)?\s*"
    r"(?P<suffix>dollars?|USD|CNY|RMB|HKD|EUR|GBP|yuan|人民币|美元|港元)?",
    re.IGNORECASE,
)
DOCKET_PATTERNS = (
    re.compile(r"\b(?:Case|Docket|Civil\s+Action)\s*(?:No\.?|Number|#)?\s*[:：]?\s*(?P<v>[A-Za-z0-9][A-Za-z0-9:()./_-]{3,})", re.I),
    re.compile(r"案号\s*[:：]?\s*(?P<v>[（(]?\d{4}[）)][^\s，。,；;]{3,})"),
)
TYPE_RULES = (
    ("regulatory-enforcement", ("enforcement action", "行政处罚", "处罚决定", "罚款")),
    ("regulatory-investigation", ("formal investigation", "subpoena", "立案调查", "监管调查")),
    ("criminal", ("criminal prosecution", "indictment", "刑事诉讼", "刑事案件")),
    ("administrative", ("administrative litigation", "行政诉讼")),
    ("arbitration", ("arbitration", "arbitral", "仲裁")),
    ("civil", ("civil action", "class action", "complaint", "litigation", "lawsuit", "民事诉讼", "诉讼")),
)
TOPIC_RULES = (
    ("patent-ip", ("patent", "trademark", "专利", "商标", "知识产权")),
    ("securities", ("securities", "shareholder", "证券", "股东")),
    ("antitrust", ("antitrust", "反垄断")),
    ("employment", ("employment", "labor", "劳动")),
    ("product-liability", ("product liability", "recall", "产品责任", "召回")),
    ("contract", ("contract", "breach", "合同", "违约")),
    ("environmental", ("environmental", "pollution", "环境", "污染")),
    ("data-privacy", ("privacy", "data breach", "隐私", "数据泄露")),
    ("tax", ("tax", "税务", "税收")),
)
ORG_PATTERN = re.compile(
    r"[A-Z][A-Za-z0-9&'.-]*(?:\s+[A-Z][A-Za-z0-9&'.-]*){0,7}\s+"
    r"(?:Inc\.?|Corporation|Corp\.?|LLC|Ltd\.?|Limited|plc|Commission|Department|Agency)"
    r"|[\u4e00-\u9fffA-Za-z0-9（）()]{2,30}(?:股份有限公司|有限责任公司|有限公司|委员会|管理局|人民法院)"
)
MULTIPLIERS = {
    "": 1.0, "thousand": 1_000.0, "million": 1_000_000.0, "mn": 1_000_000.0,
    "billion": 1_000_000_000.0, "bn": 1_000_000_000.0, "元": 1.0,
    "万": 10_000.0, "万元": 10_000.0, "亿": 100_000_000.0, "亿元": 100_000_000.0,
}


def _item(match: re.Match[str], value: Any, confidence: str = "high") -> dict[str, Any]:
    return {
        "value": value,
        "evidence_text": match.group(0),
        "span": {"start": match.start(), "end": match.end()},
        "confidence": confidence,
    }


def extract_dates(text: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[tuple[int, int, str]] = set()
    for pattern in DATE_PATTERNS:
        for match in pattern.finditer(text):
            try:
                month = match.groupdict().get("m")
                if month is None:
                    month = MONTHS[match.group("month").lower()]
                value = date(int(match.group("y")), int(month), int(match.group("d"))).isoformat()
            except ValueError:
                continue
            key = (match.start(), match.end(), value)
            if key not in seen:
                seen.add(key)
                found.append(_item(match, value))
    return sorted(found, key=lambda value: value["span"]["start"])


def _currency(prefix: str, suffix: str) -> str | None:
    token = f"{prefix} {suffix}".upper()
    if "HK$" in token or "HKD" in token or "港元" in token:
        return "HKD"
    if "EUR" in token or "€" in token:
        return "EUR"
    if "GBP" in token or "£" in token:
        return "GBP"
    if any(value in token for value in ("USD", "US$", "DOLLAR", "美元", "$")):
        return "USD"
    if any(value in token for value in ("CNY", "RMB", "人民币", "YUAN")):
        return "CNY"
    return None


def extract_amounts(text: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for match in MONEY_PATTERN.finditer(text):
        prefix, suffix = match.group("prefix") or "", match.group("suffix") or ""
        unit = (match.group("unit") or "").lower()
        if not (prefix or suffix or unit in {"元", "万", "万元", "亿", "亿元"}):
            continue
        amount = float(match.group("number").replace(",", "")) * MULTIPLIERS.get(unit, 1.0)
        currency = _currency(prefix, suffix)
        if currency is None and unit in {"元", "万", "万元", "亿", "亿元"}:
            currency = "CNY"
        candidate = _item(match, amount, "high" if currency else "medium")
        candidate.update({"currency": currency, "unit": unit or None})
        found.append(candidate)
    return found


def extract_dockets(text: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for pattern in DOCKET_PATTERNS:
        for match in pattern.finditer(text):
            found.append(_item(match, match.group("v").rstrip(".,;，。；")))
    return found


def extract_keywords(text: str, rules: Any) -> list[dict[str, Any]]:
    lowered = text.lower()
    found: list[dict[str, Any]] = []
    for value, keywords in rules:
        for keyword in keywords:
            index = lowered.find(keyword.lower())
            if index >= 0:
                found.append({
                    "value": value,
                    "evidence_text": text[index:index + len(keyword)],
                    "span": {"start": index, "end": index + len(keyword)},
                    "confidence": "medium",
                })
                break
    return found


def extract_entities(text: str, context: dict[str, Any] | None) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    names: list[str] = []
    canonical_name: str | None = None
    if context:
        if isinstance(context.get("legal_name"), str):
            canonical_name = context["legal_name"].strip()
            names.append(canonical_name)
        if isinstance(context.get("aliases"), list):
            names.extend(value.strip() for value in context["aliases"] if isinstance(value, str))
    for name in filter(None, names):
        match = re.search(re.escape(name), text, re.I)
        resolved = canonical_name or name
        if match and resolved.casefold() not in seen:
            seen.add(resolved.casefold())
            candidate = _item(match, resolved, "high")
            candidate["matched_name"] = name
            found.append(candidate)
    for match in ORG_PATTERN.finditer(text):
        value = match.group(0).strip()
        if value.casefold() not in seen:
            seen.add(value.casefold())
            found.append(_item(match, value, "medium"))
    return found


def _segments(text: str) -> list[tuple[str, int]]:
    paragraphs: list[tuple[str, int]] = []
    for match in re.finditer(r"(?:^|\n\s*\n)(?P<body>\S[\s\S]*?)(?=\n\s*\n|$)", text):
        body = match.group("body").strip()
        if body and (extract_keywords(body, TYPE_RULES) or extract_dockets(body)):
            paragraphs.append((body, match.start("body")))
    dockets = {item["value"] for body, _ in paragraphs for item in extract_dockets(body)}
    return paragraphs if len(paragraphs) > 1 and len(dockets) > 1 else [(text, 0)]


def _shift(items: list[dict[str, Any]], offset: int) -> list[dict[str, Any]]:
    for item in items:
        item["span"]["start"] += offset
        item["span"]["end"] += offset
    return items


def extract_document(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ExtractionError("Input must be a JSON object.")
    text, source = payload.get("text"), payload.get("source")
    if not isinstance(text, str) or not text.strip():
        raise ExtractionError("Input field 'text' must be a non-empty string.")
    if not isinstance(source, dict):
        raise ExtractionError("Input field 'source' must be an object.")
    for field in ("id", "title", "url", "tier"):
        if field not in source:
            raise ExtractionError(f"Source field {field!r} is required.")
    for field in ("id", "title", "url"):
        if not isinstance(source[field], str) or not source[field].strip():
            raise ExtractionError(f"Source field {field!r} must be a non-empty string.")
    if isinstance(source["tier"], bool) or not isinstance(source["tier"], int) or not 1 <= source["tier"] <= 4:
        raise ExtractionError("Source tier must be an integer from 1 to 4.")
    context = payload.get("entity_context")
    if context is not None and not isinstance(context, dict):
        raise ExtractionError("entity_context must be an object when provided.")
    candidates: list[dict[str, Any]] = []
    for index, (segment, offset) in enumerate(_segments(text), start=1):
        case_types = _shift(extract_keywords(segment, TYPE_RULES), offset)
        warnings = ["Verify every candidate against the source before promoting it to a confirmed fact."]
        if not case_types:
            warnings.append("No supported legal-event type was identified.")
        candidates.append({
            "candidate_id": f"candidate-{index}",
            "source_id": source["id"],
            "candidate_only": True,
            "case_types": case_types,
            "topics": _shift(extract_keywords(segment, TOPIC_RULES), offset),
            "docket_numbers": _shift(extract_dockets(segment), offset),
            "dates": _shift(extract_dates(segment), offset),
            "amounts": _shift(extract_amounts(segment), offset),
            "entities": _shift(extract_entities(segment, context), offset),
            "warnings": warnings,
        })
    return {
        "extraction_status": "candidate_only",
        "source": source,
        "entity_context": context,
        "candidates": candidates,
        "warnings": [
            "This conservative extractor may miss entities, roles, dates, amounts, or case types.",
            "Tier 3/4 material cannot confirm a case without Tier 1/2 corroboration.",
        ],
    }


def write_json(data: dict[str, Any], output: Path | None) -> None:
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if output is None:
        sys.stdout.write(rendered)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Extract conservative legal-event candidates from UTF-8 JSON input.")
    parser.add_argument("--input", required=True, type=Path, help="JSON containing text, source and optional entity_context")
    parser.add_argument("--output", type=Path, help="Optional JSON output path; defaults to stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        write_json(extract_document(json.loads(args.input.read_text(encoding="utf-8"))), args.output)
        return 0
    except (OSError, UnicodeError, json.JSONDecodeError, ExtractionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
