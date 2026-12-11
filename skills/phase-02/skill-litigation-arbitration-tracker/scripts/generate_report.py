#!/usr/bin/env python3
"""Render a validated litigation research bundle as Markdown."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from validate_output import DEFAULT_SCHEMA, validate_bundle


class ReportError(ValueError):
    pass


FACTOR_LABELS = {
    "zh": {
        "financial_exposure": "财务敞口",
        "regulatory_impact": "监管影响",
        "operational_dependency": "经营依赖",
        "reputation_impact": "声誉影响",
        "investor_attention": "投资者关注",
    },
    "en": {
        "financial_exposure": "Financial exposure",
        "regulatory_impact": "Regulatory impact",
        "operational_dependency": "Operational dependency",
        "reputation_impact": "Reputation impact",
        "investor_attention": "Investor attention",
    },
}


def _cell(value: Any) -> str:
    if value is None:
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _source_links(source_ids: list[str], sources: dict[str, dict[str, Any]]) -> str:
    links: list[str] = []
    for source_id in source_ids:
        source = sources.get(source_id)
        if source:
            links.append(f"[{source_id}]({source['url']})")
        else:
            links.append(source_id)
    return ", ".join(links) or "—"


def _merge_source_ids(*groups: list[str]) -> list[str]:
    return list(dict.fromkeys(source_id for group in groups for source_id in group))


def _amount(exposure: dict[str, Any], language: str) -> str:
    amount, currency = exposure.get("amount"), exposure.get("currency")
    if amount is None:
        return "未知" if language == "zh" else "Unknown"
    return f"{currency or ''} {amount:,.2f}".strip()


def _score_text(materiality: dict[str, Any]) -> str:
    score = materiality.get("score")
    return "—" if score is None else f"{score:.1f}/10"


LABELS = {
    "zh": {
        "title": "诉讼、仲裁与监管投资研究备忘录", "scope": "研究范围与数据状态",
        "summary": "执行摘要", "cases": "案件列表", "timeline": "案件时间线",
        "financial": "财务风险", "business": "业务与投资影响", "score": "重要性评分",
        "monitor": "后续监控事项", "unknown": "不确定性", "unverified": "未验证线索",
        "sources": "来源", "limits": "限制与边界", "question": "研究问题",
        "entity": "实体", "period": "期间", "asof": "截至日期", "coverage": "覆盖说明",
        "case_count": "案件数", "severity_distribution": "严重度分布", "highest_score": "最高单案分",
        "research_status": "研究状态",
        "search_log": "检索覆盖日志",
        "no_cases": "在所列时间范围和已检索来源中未发现已验证事件；这不表示该实体不存在任何法律事项。",
        "entity_unresolved": "未能从官方来源唯一确认研究实体，因此未创建案件或评分。请提供 CIK、ISIN、LEI、交易所页面或公司官方披露后再继续。",
    },
    "en": {
        "title": "Litigation, Arbitration and Regulatory Investment Memo", "scope": "Research Scope and Data Status",
        "summary": "Executive Summary", "cases": "Case List", "timeline": "Case Timeline",
        "financial": "Financial Risk", "business": "Business and Investment Impact", "score": "Materiality Score",
        "monitor": "Monitoring Items", "unknown": "Uncertainties", "unverified": "Unverified Leads",
        "sources": "Sources", "limits": "Limitations and Boundaries", "question": "Research question",
        "entity": "Entity", "period": "Period", "asof": "As of", "coverage": "Coverage statement",
        "case_count": "Case count", "severity_distribution": "Severity distribution", "highest_score": "Highest single-case score",
        "research_status": "Research status",
        "search_log": "Search Coverage Log",
        "no_cases": "No verified event was found in the stated period and searched sources; this does not mean that the entity has no legal matters.",
        "entity_unresolved": "The research entity could not be uniquely confirmed from official sources, so no case or score was created. Provide a CIK, ISIN, LEI, exchange page, or official filing before continuing.",
    },
}


def _render_case(case: dict[str, Any], sources: dict[str, dict[str, Any]], language: str) -> list[str]:
    labels = LABELS[language]
    field_sources = case["field_source_ids"]
    lines = [f"### {case['case_title']}", ""]
    if language == "zh":
        lines.extend([
            f"- 案件 ID：`{case['case_id']}`",
            f"- 标题来源：{_source_links(field_sources['case_title'], sources)}",
            f"- 类型/主题：`{case['case_type']}` / {', '.join(case['topics']) or '—'}；证据：{_source_links(_merge_source_ids(field_sources['case_type'], field_sources['topics']), sources)}",
            f"- 辖区/机构：{case['jurisdiction']} / {_cell(case['forum'])}；证据：{_source_links(_merge_source_ids(field_sources['jurisdiction'], field_sources['forum']), sources)}",
            f"- 案号：{_cell(case['docket_number'])}；证据：{_source_links(field_sources['docket_number'], sources)}",
            f"- 验证状态：`{case['verification_status']}`",
            f"- 当前状态：{case['current_status']['label']}（截至 {case['current_status']['as_of_date']}）",
            f"- 事实来源：{_source_links(case['source_ids'], sources)}", "",
        ])
    else:
        lines.extend([
            f"- Case ID: `{case['case_id']}`",
            f"- Title evidence: {_source_links(field_sources['case_title'], sources)}",
            f"- Type/topics: `{case['case_type']}` / {', '.join(case['topics']) or '—'}; evidence: {_source_links(_merge_source_ids(field_sources['case_type'], field_sources['topics']), sources)}",
            f"- Jurisdiction/forum: {case['jurisdiction']} / {_cell(case['forum'])}; evidence: {_source_links(_merge_source_ids(field_sources['jurisdiction'], field_sources['forum']), sources)}",
            f"- Docket number: {_cell(case['docket_number'])}; evidence: {_source_links(field_sources['docket_number'], sources)}",
            f"- Verification: `{case['verification_status']}`",
            f"- Current status: {case['current_status']['label']} (as of {case['current_status']['as_of_date']})",
            f"- Fact sources: {_source_links(case['source_ids'], sources)}", "",
        ])
    lines.extend([f"#### {labels['timeline']}", "", "| Date | Status | Event | Evidence |", "|---|---|---|---|"])
    for event in sorted(case["timeline"], key=lambda value: (value["date"] is None, value["date"] or "")):
        lines.append(
            f"| {_cell(event['date'])} | {event['event_status']} | {_cell(event['event'])} | "
            f"{_source_links(event['source_ids'], sources)} |"
        )
    if not case["timeline"]:
        lines.append("| — | — | — | — |")
    exposure, impact = case["financial_exposure"], case["investment_impact"]
    lines.extend(["", f"#### {labels['financial']}", ""])
    if language == "zh":
        lines.extend([
            f"- 金额：{_amount(exposure, language)}（`{exposure['basis']}`，置信度 `{exposure['confidence']}`）",
            f"- 分析：{impact['financial']}",
            f"- 证据：{_source_links(exposure['source_ids'], sources)}", "",
            f"#### {labels['business']}", "",
            f"- 经营：{impact['operational']}", f"- 声誉：{impact['reputation']}",
            f"- 投资相关性：{impact['investor_relevance']}",
            f"- 催化剂：{'；'.join(impact['catalysts']) or '—'}",
            f"- 分析依据：{_source_links(impact['evidence_source_ids'], sources)}", "",
        ])
    else:
        lines.extend([
            f"- Amount: {_amount(exposure, language)} (`{exposure['basis']}`, confidence `{exposure['confidence']}`)",
            f"- Analysis: {impact['financial']}",
            f"- Evidence: {_source_links(exposure['source_ids'], sources)}", "",
            f"#### {labels['business']}", "",
            f"- Operational: {impact['operational']}", f"- Reputation: {impact['reputation']}",
            f"- Investor relevance: {impact['investor_relevance']}",
            f"- Catalysts: {'; '.join(impact['catalysts']) or '—'}",
            f"- Analysis evidence: {_source_links(impact['evidence_source_ids'], sources)}", "",
        ])
    materiality = case["investment_materiality"]
    lines.extend([
        f"#### {labels['score']}: {_score_text(materiality)} — {materiality['severity']} ({materiality['status']})", "",
        f"{materiality['reason']} Coverage: {materiality['coverage_percent']:.1f}%.", "",
        "| Factor | Score | Weight | Contribution | Reason | Evidence |", "|---|---:|---:|---:|---|---|",
    ])
    for name, factor in materiality["factors"].items():
        lines.append(
            f"| {FACTOR_LABELS[language][name]} | {_cell(factor['score'])} | {factor['weight']:.0%} | "
            f"{_cell(factor['contribution'])} | {_cell(factor['reason'])} | {_source_links(factor['source_ids'], sources)} |"
        )
    lines.extend(["", f"#### {labels['monitor']}", ""])
    for item in case["monitoring_items"]:
        lines.append(
            f"- **{item['item']}** — {item['trigger']} (`{item['cadence']}`; "
            f"{_source_links(item['source_ids'], sources)})"
        )
    if not case["monitoring_items"]:
        lines.append("- —")
    lines.extend(["", f"#### {labels['unknown']}", ""])
    if case["uncertainties"]:
        lines.extend(f"- {value}" for value in case["uncertainties"])
    else:
        lines.append("- —")
    lines.append("")
    return lines


def generate_report(bundle: dict[str, Any], language: str = "auto", schema_path: Path = DEFAULT_SCHEMA) -> str:
    errors, _warnings = validate_bundle(bundle, schema_path)
    if errors:
        raise ReportError("Bundle validation failed:\n- " + "\n- ".join(errors))
    chosen = bundle["language"] if language == "auto" else language
    if chosen not in LABELS:
        raise ReportError("Language must be auto, zh or en.")
    labels, sources = LABELS[chosen], {source["id"]: source for source in bundle["sources"]}
    entity, summary, coverage = bundle["entity"], bundle["entity_summary"], bundle["coverage"]
    lines = [f"# {labels['title']}", "", f"## {labels['scope']}", ""]
    lines.extend([
        f"- **{labels['question']}**: {bundle['research_question']}",
        f"- **{labels['entity']}**: {entity['legal_name']} ({', '.join(item['symbol'] for item in entity['tickers']) or '—'})",
        f"- **{labels['period']}**: {bundle['period']['start_date']} — {bundle['period']['end_date']}",
        f"- **{labels['asof']}**: {bundle['as_of_date']}",
        f"- **{labels['research_status']}**: `{bundle['research_status']}`",
        f"- **{labels['coverage']}**: {coverage['completeness_statement']}", "",
        f"## {labels['summary']}", "", summary["synthesis"], "",
    ])
    if not bundle["cases"]:
        empty_message = labels["entity_unresolved"] if bundle["research_status"] == "entity_unresolved" else labels["no_cases"]
        lines.extend([empty_message, ""])
    lines.extend([
        f"- {labels['case_count']}: {summary['case_count']}",
        f"- {labels['severity_distribution']}: LOW {summary['severity_counts']['LOW']} / MEDIUM {summary['severity_counts']['MEDIUM']} / "
        f"HIGH {summary['severity_counts']['HIGH']} / INSUFFICIENT_DATA {summary['severity_counts']['INSUFFICIENT_DATA']}",
        f"- {labels['highest_score']}: {_cell(summary['highest_case_score'])}", "",
        f"## {labels['cases']}", "", "| Case | Type | Status | Score | Severity |", "|---|---|---|---:|---|",
    ])
    for case in bundle["cases"]:
        materiality = case["investment_materiality"]
        lines.append(
            f"| {_cell(case['case_title'])} | {case['case_type']} | {_cell(case['current_status']['label'])} | "
            f"{_score_text(materiality)} | {materiality['severity']} |"
        )
    if not bundle["cases"]:
        lines.append("| — | — | — | — | — |")
    lines.append("")
    for case in bundle["cases"]:
        lines.extend(_render_case(case, sources, chosen))
    return _render_tail(lines, bundle, sources, labels, chosen)


def _render_tail(
    lines: list[str], bundle: dict[str, Any], sources: dict[str, dict[str, Any]],
    labels: dict[str, str], language: str,
) -> str:
    if bundle["unverified_claims"]:
        lines.extend([f"## {labels['unverified']}", ""])
        for claim in bundle["unverified_claims"]:
            lines.append(
                f"- {claim['claim']} — {claim['reason']} "
                f"({_source_links(claim['evidence_source_ids'], sources)})"
            )
        lines.append("")
    lines.extend([f"## {labels['search_log']}", ""])
    if language == "zh":
        lines.extend(["| 辖区 | 路由 | 状态 | 核对日期 | 查询摘要 |", "|---|---|---|---|---|"])
    else:
        lines.extend(["| Jurisdiction | Route | Status | Checked | Query |", "|---|---|---|---|---|"])
    for entry in bundle["coverage"]["search_log"]:
        lines.append(
            f"| {_cell(entry['jurisdiction'])} | [{_cell(entry['route'])}]({entry['url']}) | "
            f"{entry['status']} | {entry['checked_at']} | {_cell(entry['query_summary'])} |"
        )
    lines.extend(["", f"## {labels['sources']}", ""])
    for source in bundle["sources"]:
        lines.append(
            f"- [{source['id']}] [{source['title']}]({source['url']}) — "
            f"Tier {source['tier']}, {source['publisher']}, published {_cell(source['published_date'])}, "
            f"accessed {source['accessed_at']}"
        )
    if not bundle["sources"]:
        lines.append("- —")
    lines.extend(["", f"## {labels['limits']}", ""])
    for limitation in bundle["coverage"]["limitations"]:
        lines.append(f"- {limitation}")
    if not bundle["coverage"]["limitations"]:
        lines.append("- —")
    lines.extend(["", f"> {bundle['disclaimer']}", ""])
    return "\n".join(lines)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Render a validated litigation research bundle as Markdown.")
    parser.add_argument("--input", required=True, type=Path, help="Research bundle JSON")
    parser.add_argument("--output", type=Path, help="Optional Markdown path; defaults to stdout")
    parser.add_argument("--language", choices=["auto", "zh", "en"], default="auto")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA, help="JSON Schema path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        bundle = json.loads(args.input.read_text(encoding="utf-8"))
        report = generate_report(bundle, args.language, args.schema)
        if args.output is None:
            sys.stdout.write(report)
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(report, encoding="utf-8")
        return 0
    except (OSError, UnicodeError, json.JSONDecodeError, ReportError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
