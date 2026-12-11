from __future__ import annotations

import pytest

from market_breadth.errors import DataContractError
from market_breadth.reporting import render_markdown


UNIVERSES = ("all_a", "hs300", "zz500", "chinext", "star50")


def _complete_payload() -> dict[str, object]:
    return {
        "date": "2026-08-11",
        "benchmark_symbols": [f"IDX{i}" for i in range(5)],
        "universes": {
            universe: {"date": "2026-08-11", "state": "bottom_repair"}
            for universe in UNIVERSES
        },
        "index_comparison": [
            {"date": "2026-08-11", "benchmark_index": f"IDX{i}", "status": "aligned"}
            for i in range(5)
        ],
        "pairwise_spreads": [],
        "cross_universe_state": {},
        "data_quality": {"date": "2026-08-11", "status": "pass"},
    }


def test_report_contains_only_payload_facts() -> None:
    payload = _complete_payload()

    report = render_markdown(payload)

    assert "数据日期：2026-08-11" in report
    assert "不构成投资建议" in report
    assert "政策利好" not in report
    assert "建议买入" not in report


def test_report_uses_supplied_state_and_structure_phrase_mappings() -> None:
    payload = _complete_payload()
    report = render_markdown(
        payload,
        phrases={"bottom_repair": "自定义修复短语"},
        structure_phrases={"aligned": "自定义同步短语"},
    )

    assert "自定义修复短语" in report
    assert "自定义同步短语" in report


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload["index_comparison"][0].update(benchmark_index="WRONG"),
        lambda payload: payload.update(benchmark_symbols=[f"OTHER{i}" for i in range(5)]),
    ],
)
def test_report_rejects_index_labels_not_matching_configured_benchmarks(mutate) -> None:
    payload = _complete_payload()
    mutate(payload)

    with pytest.raises(DataContractError, match="benchmark"):
        render_markdown(payload)


def test_report_accepts_configured_benchmark_names_as_index_labels() -> None:
    payload = _complete_payload()
    payload["benchmark_symbols"] = [f"IDX{i}" for i in range(5)]
    payload["benchmark_names"] = {f"name{i}": f"IDX{i}" for i in range(5)}
    payload["index_comparison"] = [
        {"date": "2026-08-11", "benchmark_index": f"name{i}", "status": "aligned"}
        for i in range(5)
    ]

    assert "name0" in render_markdown(payload)


@pytest.mark.parametrize(
    "field, mutate",
    [
        ("universes", lambda value: {**value, "all_a": None}),
        ("universes", lambda value: {**value, "other": value["all_a"]}),
        ("index_comparison", lambda value: value[:-1]),
        ("index_comparison", lambda value: value + [value[0]]),
    ],
)
def test_report_rejects_incomplete_or_duplicate_five_state_output(field, mutate) -> None:
    payload = _complete_payload()
    payload[field] = mutate(payload[field])

    with pytest.raises(DataContractError):
        render_markdown(payload)
