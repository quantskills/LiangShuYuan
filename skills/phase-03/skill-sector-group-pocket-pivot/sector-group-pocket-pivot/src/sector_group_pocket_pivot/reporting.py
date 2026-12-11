"""Structured output and evidence-constrained Chinese Markdown reporting."""

from __future__ import annotations

import math
from numbers import Real
from typing import Any, cast

from .models import SectorResult
from .pipeline import ScanResult

_DISCLAIMER = "仅供研究与教育，不构成投资建议，不承诺收益。"


def _finite(value: Any) -> Any:
    if isinstance(value, Real) and not math.isfinite(value):
        raise ValueError("report values must be finite")
    if isinstance(value, dict):
        return {str(key): _finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(item) for item in value]
    return value


def _sector_summary(sector: SectorResult) -> dict[str, Any]:
    evidence = [
        {"class": "count_or_rate", "metric": "signals", "value": sector.signals},
        {"class": "quality", "metric": "median_quality", "value": sector.median_quality},
        {"class": "statistics", "metric": "fisher_pvalue", "value": sector.fisher_pvalue},
    ]
    warnings: list[str] = []
    if sector.state.value == "INSUFFICIENT_DATA":
        warnings.append("数据覆盖不足，不能作出行业方向结论。")
    if sector.rate_multiple_infinite:
        warnings.append("市场基准信号率为零，倍率按无穷大处理；请结合样本量解读。")
    return {
        "sector_code": sector.industry_code,
        "sector_name": sector.industry_name,
        "state": sector.state.value,
        "eligible_members": sector.eligible_members,
        "signals": sector.signals,
        "coverage": sector.coverage,
        "sector_rate": sector.sector_rate,
        "market_rate": sector.market_rate,
        "fisher_pvalue": sector.fisher_pvalue,
        "median_quality": sector.median_quality,
        "strength_score": sector.strength_score,
        "rate_multiple": sector.rate_multiple,
        "rate_multiple_infinite": sector.rate_multiple_infinite,
        "group_zscore": sector.group_zscore,
        "evidence": evidence,
        "warnings": warnings,
        "disclaimer": _DISCLAIMER,
    }


def build_sector_summary(
    result: ScanResult,
    strict_by_sector: dict[str, list[dict[str, str]]] | None = None,
) -> dict[str, Any]:
    """Build the closed-world JSON contract from typed scan fields only."""
    if not isinstance(result, ScanResult):
        raise TypeError("build_sector_summary expects ScanResult")
    rejections = [
        {"symbol": symbol, "reason_code": reason}
        for record in result.stock_rejections
        for symbol, reason in record.items()
    ]
    sector_stocks = strict_by_sector or {}
    summary = {
        "schema_version": "1.0",
        "analysis_date": result.analysis_date,
        "rule_version": result.rule_version,
        "data_version": result.data_version,
        "coverage": {
            "scanned": result.quality_metrics.get("scanned", 0),
            "eligible": result.quality_metrics.get("eligible", 0),
            "rejected": result.quality_metrics.get("rejected", len(rejections)),
            "sector_count": len(result.sectors),
        },
        "sectors": [
            {**_sector_summary(sector), "signal_stocks": sector_stocks.get(sector.industry_code, [])}
            for sector in result.sectors
        ],
        "stock_rejections": rejections,
        "quality_metrics": {
            "scanned": result.quality_metrics.get("scanned", 0),
            "eligible": result.quality_metrics.get("eligible", 0),
            "rejected": result.quality_metrics.get("rejected", len(rejections)),
            "corporate_action_mismatches": result.quality_metrics.get(
                "corporate_action_mismatches", 0
            ),
        },
        "warnings": [
            warning for sector in result.sectors for warning in _sector_summary(sector)["warnings"]
        ],
        "disclaimer": _DISCLAIMER,
    }
    return cast(dict[str, Any], _finite(summary))


def render_markdown(summary: dict[str, Any]) -> str:
    """Render Markdown from the structured contract without adding new claims."""
    lines = [
        "# 行业组 Pocket Pivot 扫描摘要",
        "",
        f"- 分析日期：{summary['analysis_date']}",
        f"- 覆盖：扫描 {summary['coverage']['scanned']}，合格 {summary['coverage']['eligible']}，拒绝 {summary['coverage']['rejected']}",
        "",
        "## 行业结果",
    ]
    for sector in summary["sectors"]:
        lines.extend(
            [
                "",
                f"### {sector['sector_code']} {sector['sector_name']}：{sector['state']}",
                f"- 覆盖：{sector['coverage']:.2%}；信号：{sector['signals']}；行业率：{sector['sector_rate']:.2%}；市场率：{sector['market_rate']:.2%}",
                "- 证据："
                + "；".join(f"{item['class']}={item['value']}" for item in sector["evidence"]),
                "- 警告：" + ("；".join(sector["warnings"]) if sector["warnings"] else "无"),
            ]
        )
        signal_stocks = sector.get("signal_stocks", [])
        if signal_stocks:
            stock_parts = [
                f"{s['symbol']}({s['name']})" if s.get("name") else s["symbol"]
                for s in signal_stocks
            ]
            lines.append(f"- 口袋支点个股：{' '.join(stock_parts)}")
    lines.extend(["", f"免责声明：{summary['disclaimer']}"])
    return "\n".join(lines) + "\n"


def build_markdown_report(result: ScanResult) -> str:
    return render_markdown(build_sector_summary(result))


def build_sector_markdown(result: ScanResult) -> str:
    return build_markdown_report(result)
