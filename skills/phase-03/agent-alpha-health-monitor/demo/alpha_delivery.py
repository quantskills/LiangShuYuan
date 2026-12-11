"""Offline six-screen BUILD delivery demonstration."""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alpha_health_monitor.scripts.baseline import register_baseline
from alpha_health_monitor.scripts.monitor import run, write_json
from alpha_health_monitor.scripts.production import (
    BUILD_COLUMNS,
    DEFAULT_BUILD_ID,
    HEALTH_SUMMARY_RESULT_TYPE,
    export_build_result,
    query_results,
)
from common.canonical import atomic_write_json
from demo.fixtures import fixture


TRADE_DATE = "2026-09-04"
BASELINE_DATES = ("2026-09-01", "2026-09-02", "2026-09-03")
STAGES = (
    ("normal", "正常", "16:00:00"),
    ("mean_drift", "均值漂移", "16:01:00"),
    ("persistent_escalation", "持续异常升级", "16:02:00"),
    ("recovery", "恢复", "16:03:00"),
)
STAGE_COUNT = 6
DATABASE_NAME = "数据库.parquet"
DATA_VERSION = "alpha-health-build.v1"


def _shifted_fixture(day: str) -> list[dict[str, Any]]:
    rows = copy.deepcopy(fixture(day))
    for row in rows:
        row["factor_value"] += 3.0
    return rows


def _non_negative_float(value: str) -> float:
    try:
        result = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("pause seconds must be a number") from exc
    if result < 0:
        raise argparse.ArgumentTypeError("pause seconds must be non-negative")
    return result


def _clear_screen() -> None:
    os.system("cls" if os.name == "nt" else "clear")


def _pause_after_reading(seconds: float) -> None:
    print(f"结果阅读暂停：{seconds:g} 秒（读取已完成，不是计算等待）")
    if seconds:
        time.sleep(seconds)


def _short(value: Any, limit: int = 78) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _evidence(report: dict[str, Any]) -> dict[str, Any]:
    item = (report.get("alerts") or [None])[0]
    kind = "alert"
    if item is None:
        item = (report.get("recoveries") or [None])[0]
        kind = "recovery"
    if item is None:
        return {"kind": "none", "alert_level": None, "consecutive_count": 0,
                "reason": "无告警", "baseline": None, "current": None}
    return {
        "kind": kind,
        "alert_level": item.get("alert_level"),
        "consecutive_count": item.get("consecutive_count", item.get("incident_consecutive_count", 0)),
        "reason": item.get("trigger_reason", item.get("reason", item.get("suggestion", "无原因字段"))),
        "baseline": item.get("historical_baseline"),
        "current": item.get("current_value"),
        "anomaly_type": item.get("anomaly_type"),
    }


def _present_baseline(pause_seconds: float) -> None:
    _clear_screen()
    print("阶段 1/6：baseline 基线")
    print("读取 acceptance fixture，登记 4 个资产、3 个历史日期。")
    print("实际结果：资产数=4，历史日期数=3，来源=synthetic fixture")
    _pause_after_reading(pause_seconds)


def _present_stage(stage: dict[str, Any], pause_seconds: float) -> None:
    _clear_screen()
    print(f"阶段 {stage['screen']}/6：{stage['label']}")
    print("执行既有 monitor.run，随后写 JSON、同一 BUILD Parquet 并只读回查。")
    print(f"实际结果：状态={stage['health_status']}，告警数={stage['alert_count']}，恢复数={stage['recovery_count']}")
    evidence = stage["evidence"]
    if evidence.get("kind") == "recovery":
        print(f"证据：已恢复告警的历史证据；类型={evidence.get('anomaly_type') or evidence['kind']}，等级={evidence.get('alert_level') or '-'}，连续={evidence['consecutive_count']}")
        print(f"发生时原因（非当前观测）：{str(evidence['reason'])[:78]}")
        print(f"发生时基线（非当前观测）：{_short(evidence['baseline'], 62)}")
        print(f"发生时值（非当前观测）：{_short(evidence['current'], 62)}")
    else:
        print(f"告警证据：类型={evidence.get('anomaly_type') or evidence['kind']}，等级={evidence.get('alert_level') or '-'}，连续={evidence['consecutive_count']}")
        print(f"原因：{str(evidence['reason'])[:92]}")
        print(f"基线：{_short(evidence['baseline'])}")
        print(f"当前值：{_short(evidence['current'])}")
    print(f"同库回读：rows={stage['database_row_count']}，query_count={stage['query_count']}")
    _pause_after_reading(pause_seconds)


def _present_build(stage: dict[str, Any], delivery: dict[str, Any], pause_seconds: float) -> None:
    _clear_screen()
    print("阶段 6/6：BUILD upsert + 只读查询")
    print("同一数据库已按稳定键逐阶段更新；当前仅保留一条健康摘要。")
    print(f"数据库：{DATABASE_NAME}，最终行数={stage['database_row_count']}，查询次数={delivery['query_count']}")
    print("字段：" + ", ".join(BUILD_COLUMNS))
    print(f"工具/数据版本：{DATA_VERSION}；Alpha版本：{delivery['alpha_version']}")
    print(f"查询健康摘要：状态={delivery['state']['final_health_status']}，开放事件={delivery['state']['open_incident_count']}")
    print(f"upsert去重：{delivery['upsert_proof']['distinct_key_count']} 个稳定键，最终数据库=1行")
    print("delivery.json：已写出，可据此准确停止录像")
    _pause_after_reading(pause_seconds)


def _stage_config(registry: Path, state: dict[str, Any], audit: Path, stage: str, clock: str) -> dict[str, Any]:
    return {
        "alpha_name": "acceptance_alpha", "version": "v1", "expected_version": "v1",
        "expected_data_date": TRADE_DATE, "as_of": TRADE_DATE, "max_age_days": None,
        "checked_at": f"{TRADE_DATE}T{clock}Z", "observation_id": stage,
        "registry_path": str(registry), "alert_state": state, "audit_path": str(audit),
        "escalate_after": 2, "mean_z_threshold": 3.0,
    }


def run_delivery(output_dir: Path, *, present: bool = False, pause_seconds: float = 0.0) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stages_dir = output_dir / "stages"
    stages_dir.mkdir(parents=True, exist_ok=True)
    production_dir = output_dir / "production"
    production_dir.mkdir(parents=True, exist_ok=True)
    database_path = production_dir / DATABASE_NAME
    registry = output_dir / "baseline_registry.json"
    state_path = output_dir / "alert_state.json"
    audit_path = output_dir / "audit.jsonl"
    history = [fixture(day) for day in BASELINE_DATES]
    source_rows = {
        "normal": fixture(TRADE_DATE), "mean_drift": _shifted_fixture(TRADE_DATE),
        "persistent_escalation": _shifted_fixture(TRADE_DATE), "recovery": fixture(TRADE_DATE),
    }
    atomic_write_json(output_dir / "synthetic_input.json", {"baseline": history, "stages": source_rows})
    register_baseline(history, alpha_name="acceptance_alpha", version="v1", registry_path=registry)
    if present:
        _present_baseline(pause_seconds)

    stage_rows: list[dict[str, Any]] = [{
        "screen": 1, "name": "baseline", "label": "baseline 基线", "health_status": "registered",
        "alert_count": 0, "recovery_count": 0, "database_row_count": 0, "query_count": 0,
        "evidence": {"kind": "baseline", "alert_level": None, "consecutive_count": 0,
                     "reason": "登记历史基线", "baseline": None, "current": None},
    }]
    previous_state: dict[str, Any] = {}
    reports: dict[str, dict[str, Any]] = {}
    query_count = 0
    for screen, (stage_name, label, clock) in enumerate(STAGES, start=2):
        report = run(source_rows[stage_name], _stage_config(registry, previous_state, audit_path, stage_name, clock))
        reports[stage_name] = report
        previous_state = report["alert_state"]
        atomic_write_json(state_path, previous_state)
        stage_dir = stages_dir / stage_name
        stage_dir.mkdir(parents=True, exist_ok=True)
        json_path = stage_dir / "report.json"
        write_json(report, json_path)
        export_build_result(report, database_path, {
            "build_name": "local-alpha-health-delivery", "result_type": HEALTH_SUMMARY_RESULT_TYPE,
            "result_value": 1.0 if report["health_status"] == "healthy" else 0.0,
            "data_version": DATA_VERSION, "update_time": report["checked_at"],
            "source_markers": {"source_kind": "synthetic_acceptance_fixture", "source_file": "demo/acceptance.py",
                                "stage": stage_name, "is_formal_production": False},
        })
        query_count += 1
        queried = query_results(database_path, {"alpha_version": "v1", "trade_date": TRADE_DATE})
        assert len(queried) == 1, (stage_name, queried)
        stage = {
            "screen": screen, "name": stage_name, "label": label, "health_status": report["health_status"],
            "alert_count": len(report["alerts"]), "recovery_count": len(report["recoveries"]),
            "database_row_count": len(queried), "query_count": query_count,
            "json": str(json_path.relative_to(output_dir)), "parquet": str(database_path.relative_to(output_dir)),
            "evidence": _evidence(report), "alerts": report["alerts"], "recoveries": report["recoveries"],
        }
        stage_rows.append(stage)
        if present:
            _present_stage(stage, pause_seconds)

    drift, persistent, recovery = reports["mean_drift"], reports["persistent_escalation"], reports["recovery"]
    assert reports["normal"]["health_status"] == "healthy"
    assert drift["health_status"] == "unhealthy" and persistent["health_status"] == "unhealthy"
    assert recovery["health_status"] == "healthy"
    assert drift["alerts"] and persistent["alerts"] and recovery["recoveries"]
    assert any(item["alert_level"] == "warning" for item in drift["alerts"])
    assert any(item["alert_level"] == "critical" for item in persistent["alerts"])
    assert drift["alerts"][0]["dedupe_key"] == persistent["alerts"][0]["dedupe_key"]
    assert recovery["recoveries"][0]["dedupe_key"] == drift["alerts"][0]["dedupe_key"]
    final_state = recovery["alert_state"]
    open_incidents = [item for item in final_state.get("incidents", {}).values() if item.get("status") == "open"]
    final_rows = query_results(database_path)
    query_count += 1
    assert len(final_rows) == 1
    build_stage = {
        "screen": 6, "name": "build_summary", "label": "BUILD upsert + 只读查询", "health_status": recovery["health_status"],
        "alert_count": len(recovery["alerts"]), "recovery_count": len(recovery["recoveries"]),
        "database_row_count": len(final_rows), "query_count": query_count, "parquet": str(database_path.relative_to(output_dir)),
        "evidence": _evidence(recovery), "alerts": recovery["alerts"], "recoveries": recovery["recoveries"],
    }
    stage_rows.append(build_stage)
    assertions = {
        "stage_count_is_6": len(stage_rows) == STAGE_COUNT,
        "baseline_is_4_assets_x_3_days": len(history) == 3 and all(len(rows) == 4 for rows in history),
        "normal_healthy": reports["normal"]["health_status"] == "healthy",
        "mean_drift_unhealthy": drift["health_status"] == "unhealthy",
        "persistent_escalated_critical": any(item["alert_level"] == "critical" for item in persistent["alerts"]),
        "recovery_emitted": bool(recovery["recoveries"]), "final_incidents_closed": not open_incidents,
        "same_database_upserted": all(item["parquet"] == str(database_path.relative_to(output_dir)) for item in stage_rows[1:]),
        "final_database_deduplicated": len(final_rows) == 1,
        "audit_preserved": audit_path.exists() and len(audit_path.read_text(encoding="utf-8").splitlines()) >= 4,
        "synthetic_input_saved": (output_dir / "synthetic_input.json").exists(),
    }
    assert all(assertions.values()), assertions
    delivery = {
        "status": "passed", "stage_count": STAGE_COUNT, "build_id": DEFAULT_BUILD_ID,
        "build_id_note": "本地 build_id=alpha_health_monitor，不是有效的正式生产编号。",
        "alpha_name": "acceptance_alpha", "alpha_version": "v1", "data_version": DATA_VERSION,
        "baseline": {"asset_count": 4, "day_count": 3, "dates": list(BASELINE_DATES)}, "stages": stage_rows,
        "state": {"final_health_status": recovery["health_status"], "open_incident_count": len(open_incidents),
                  "record_count": len(final_state.get("records", {}))},
        "alerts": {"mean_drift": drift["alerts"], "persistent_escalation": persistent["alerts"], "recovery": recovery["recoveries"]},
        "escalation_recovery_proof": {
            "initial_level": drift["alerts"][0]["alert_level"], "initial_consecutive_count": drift["alerts"][0]["consecutive_count"],
            "escalated_level": persistent["alerts"][0]["alert_level"], "escalated_consecutive_count": persistent["alerts"][0]["consecutive_count"],
            "same_dedupe_key": drift["alerts"][0]["dedupe_key"] == persistent["alerts"][0]["dedupe_key"],
            "recovery_count": len(recovery["recoveries"]), "recovered": not open_incidents,
        },
        "upsert_proof": {"distinct_key_count": 1, "final_row_count": len(final_rows), "same_database": True},
        "parquet": {"database": str(database_path.relative_to(output_dir)), "columns": list(BUILD_COLUMNS), "roundtrip": True},
        "query_count": query_count, "audit": "audit.jsonl", "synthetic_input": "synthetic_input.json", "assertions": assertions,
    }
    atomic_write_json(output_dir / "delivery.json", delivery)
    atomic_write_json(state_path, final_state)
    if present:
        _present_build(build_stage, delivery, pause_seconds)
    return delivery


def _print_summary(delivery: dict[str, Any], output_dir: Path) -> None:
    statuses = "，".join(f"{item['name']}={item['health_status']}" for item in delivery["stages"])
    proof = delivery["escalation_recovery_proof"]
    print(f"交付完成：stage_count={delivery['stage_count']}；{statuses}")
    print(f"告警证明：{proof['initial_level']}/{proof['initial_consecutive_count']}→{proof['escalated_level']}/{proof['escalated_consecutive_count']}→恢复{proof['recovery_count']}条")
    print(f"同库BUILD：最终{delivery['upsert_proof']['final_row_count']}行，query_count={delivery['query_count']}，断言全部通过")
    print(f"状态文件：{output_dir / 'delivery.json'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--present", action="store_true")
    parser.add_argument("--pause-seconds", type=_non_negative_float, default=0.0)
    args = parser.parse_args(argv)
    if args.present:
        input("演示即将开始；按回车后读取基线并运行各阶段：")
    delivery = run_delivery(args.output, present=args.present, pause_seconds=args.pause_seconds)
    if not args.present:
        _print_summary(delivery, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
