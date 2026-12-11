"""Deterministic, evidence-only Markdown rendering for daily payloads."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from market_breadth.errors import DataContractError


STATE_PHRASES = {
    "oversold_ice": "宽度处于历史极低区域",
    "bottom_repair": "低位宽度正在修复",
    "trend_expansion": "中短期参与度同步扩散",
    "high_boil": "多周期参与度处于历史高位",
    "high_divergence": "指数强势与内部参与度出现分化",
    "state_uncertain": "指标之间存在冲突",
    "unknown": "数据质量不足，无法分类",
}
STRUCTURE_PHRASES = {
    "broad_synchronous_expansion": "市场宽度同步扩散",
    "large_cap_index_narrow_leadership": "大盘指数领涨但内部宽度偏窄",
    "mid_cap_leadership": "中盘宽度与修复速度领先",
    "growth_led_repair": "成长板块修复领先",
    "growth_internal_divergence": "成长板块内部出现分化",
    "synchronous_contraction": "各指数同步收缩",
    "structural_conflict": "指数结构存在冲突",
    "aligned": "指数表现与参与度一致",
}
UNIVERSE_KEYS = frozenset(("all_a", "hs300", "zz500", "chinext", "star50"))

_SECTIONS = ("summary", "universes", "indices", "differences", "divergences", "evidence", "quality")


def _records(value: object) -> list[Mapping[str, object]]:
    if isinstance(value, Mapping):
        if any(key in value for key in ("date", "state", "status", "value", "evidence")):
            return [value]
        return [dict({"label": key, **item}) for key, item in value.items() if isinstance(item, Mapping)]
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [item for item in value if isinstance(item, Mapping)]
    return []


def _fact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _require_complete_universes(value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != UNIVERSE_KEYS:
        raise DataContractError("report requires exactly the five configured universes")
    if any(not isinstance(record, Mapping) for record in value.values()):
        raise DataContractError("each universe must contain a state record")
    return value


def _benchmark_label_sets(symbols: object, names: object) -> list[set[str]]:
    expected: list[set[str]] = []
    if isinstance(symbols, Mapping):
        expected.extend([{str(key) for key in symbols}, {str(value) for value in symbols.values()}])
    elif isinstance(symbols, Sequence) and not isinstance(symbols, (str, bytes)):
        expected.append({str(value) for value in symbols})
    if isinstance(names, Mapping):
        expected.extend([{str(key) for key in names}, {str(value) for value in names.values()}])
    elif isinstance(names, Sequence) and not isinstance(names, (str, bytes)):
        expected.append({str(value) for value in names})
    return [labels for labels in expected if len(labels) == 5]


def _require_complete_indices(
    value: object, symbols: object, names: object = None,
) -> list[Mapping[str, object]]:
    records = _records(value)
    labels = [record.get("benchmark_index", record.get("universe", record.get("label"))) for record in records]
    if len(records) != 5 or any(not isinstance(label, str) or not label for label in labels) or len(set(labels)) != 5:
        raise DataContractError("report requires five unique benchmark-index records")
    configured = _benchmark_label_sets(symbols, names)
    if not configured or set(labels) not in configured:
        raise DataContractError("report benchmark labels do not match configured symbols or names")
    return records


def _render_collection(
    title: str, collection: object, *, state: bool = False,
    phrases: Mapping[str, str] | None = None,
) -> list[str]:
    lines = [f"## {title}"]
    records = _records(collection)
    if not records:
        return lines + ["- 无记录", ""]
    for record in records:
        label = record.get("universe", record.get("label", record.get("benchmark_index", "")))
        if state:
            current = str(record.get("state", record.get("confirmed_state", "unknown")))
            phrase = (phrases or STATE_PHRASES).get(current, STATE_PHRASES["unknown"])
            lines.append(f"- {label}：{phrase}（状态：{current}）")
        else:
            facts = {key: value for key, value in record.items() if key != "label"}
            lines.append(f"- {label}：{_fact(facts)}")
    lines.append("")
    return lines


def render_universe_sections(universes: object, phrases: Mapping[str, str] | None = None) -> list[str]:
    return _render_collection("五个投资范围", universes, state=True, phrases=phrases)


def render_index_comparison(
    comparison: object, phrases: Mapping[str, str] | None = None,
    *, benchmark_symbols: object = None, benchmark_names: object = None, allow_partial: bool = False,
) -> list[str]:
    records = _records(comparison) if allow_partial else _require_complete_indices(comparison, benchmark_symbols, benchmark_names)
    if not records:
        raise DataContractError("report requires at least one benchmark-index record")
    lines = ["## 五个指数比较"]
    for record in records:
        label = record.get("benchmark_index", record.get("universe", record.get("label", "")))
        status = str(record.get("status", "unknown"))
        phrase = (phrases or STRUCTURE_PHRASES).get(status, STRUCTURE_PHRASES.get("unknown", status))
        lines.append(f"- {label}：{phrase}（结构：{status}）")
    lines.append("")
    return lines


def render_markdown(
    payload: Mapping[str, object],
    *,
    phrases: Mapping[str, str] | None = None,
    structure_phrases: Mapping[str, str] | None = None,
    benchmark_names: object = None,
    allow_partial: bool = False,
) -> str:
    """Render only payload facts plus fixed section labels and disclaimer."""
    universes = payload.get("universes") if allow_partial else _require_complete_universes(payload.get("universes"))
    if not isinstance(universes, Mapping) or not universes:
        raise DataContractError("report requires at least one universe")
    if not allow_partial:
        _require_complete_indices(
            payload.get("index_comparison"), payload.get("benchmark_symbols"),
            benchmark_names if benchmark_names is not None else payload.get("benchmark_names"),
        )
    lines = ["# 市场均线宽度报告", "", f"数据日期：{payload['date']}", ""]
    lines.extend(_render_collection("摘要", payload.get("cross_universe_state", {})))
    lines.extend(render_universe_sections(universes, phrases or STATE_PHRASES))
    lines.extend(render_index_comparison(
        payload.get("index_comparison", []), structure_phrases or STRUCTURE_PHRASES,
        benchmark_symbols=payload.get("benchmark_symbols"),
        benchmark_names=benchmark_names if benchmark_names is not None else payload.get("benchmark_names"),
        allow_partial=allow_partial,
    ))
    lines.extend(_render_collection("两两差异", payload.get("pairwise_spreads", [])))
    lines.extend(_render_collection("分化", payload.get("divergences", payload.get("cross_universe_state", {}))))
    lines.extend(_render_collection("证据", [e for record in _records(payload.get("universes", {})) for e in _records(record.get("evidence", []))]))
    lines.extend(_render_collection("质量警告", payload.get("data_quality", {})))
    lines.extend(["本报告仅供研究与教育使用，不构成投资建议。", ""])
    return "\n".join(lines)


__all__ = ["STATE_PHRASES", "STRUCTURE_PHRASES", "render_markdown", "render_universe_sections", "render_index_comparison"]
