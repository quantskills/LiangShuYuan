"""
sizing.report —— 产物写出与 io_index 生成

所有产物都记录 sha256；io_index.json 是"输入输出索引"的可机器校验实现，
取代原版只有字段说明、没有实际文件台账的问题。
"""
from __future__ import annotations

import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TRADE_COLUMNS = [
    "split", "model", "signal_id", "signal_time", "side", "equity_before", "h_theoretical",
    "h_after_shrink", "h_after_gate", "h_executed", "qty_requested", "qty_filled",
    "entry_time", "entry_price", "exit_time", "exit_price", "gross_pnl", "fees",
    "slippage_cost", "funding_net", "net_pnl", "liquidated", "bankrupt",
    "exit_reason", "settlement_adjustment", "liquidation_shortfall", "skip_reason", "gate_reason",
    "margin_initial", "margin_maintenance", "params_snapshot_id",
]

EQ_COLUMNS = [
    "split", "model", "timestamp_utc", "equity", "account_balance", "unrealized_pnl",
    "available_margin", "initial_margin", "maintenance_margin", "mark_price",
    "position_qty", "peak_equity", "drawdown", "liquidation_flag", "event_type",
]

METRIC_COLUMNS = [
    "model", "variant", "split", "annual_log_growth", "cagr", "mdd",
    "drawdown_duration", "tail_cvar", "liquidation_count", "avg_effective_leverage",
    "avg_margin_utilization", "total_fees", "total_funding", "total_slippage",
    "turnover", "trade_execution_rate", "gate_binding_rate", "zero_position_rate",
    "h_ratio_vs_k", "h_exec_ratio_vs_k", "mean_h", "mean_risk", "n_trades",
    "match_status", "match_error", "delta_vs_fr", "delta_vs_vol", "bootstrap_ci_low", "bootstrap_ci_high", "status",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_trades(trades: list[dict], path: Path) -> None:
    df = pd.DataFrame(trades)
    for c in TRADE_COLUMNS:
        if c not in df.columns:
            df[c] = np.nan
    df = df[TRADE_COLUMNS]
    df.to_csv(path, index=False, float_format="%.10g")


def write_equity(eq: list[dict], path: Path) -> None:
    df = pd.DataFrame(eq)
    df = df[EQ_COLUMNS]
    df.to_csv(path, index=False, float_format="%.10g")


def write_metrics(rows: list[dict], path: Path) -> None:
    df = pd.DataFrame(rows)
    for c in METRIC_COLUMNS:
        if c not in df.columns:
            df[c] = np.nan
    df[METRIC_COLUMNS].to_csv(path, index=False, float_format="%.10g")


def write_delta_curve(curve, path: Path, extra: dict | None = None) -> None:
    df = pd.DataFrame({"delta": curve.delta, "h_drk": curve.h})
    df.to_csv(path, index=False, float_format="%.10g")
    if extra:
        (path.with_suffix(".meta.json")).write_text(json.dumps(extra, indent=2), encoding="utf-8")


def write_io_index(outdir: Path, inputs: list[Path], outputs: list[Path],
                   command: str, config: dict) -> dict:
    """可机器校验的输入输出台账。"""
    def rec(p: Path, kind: str) -> dict:
        return {
            "kind": kind,
            "path": str(p),
            "bytes": p.stat().st_size if p.exists() else 0,
            "sha256": sha256(p) if p.exists() else None,
            "mtime_utc": datetime.fromtimestamp(
                p.stat().st_mtime, tz=timezone.utc).isoformat() if p.exists() else None,
        }

    index = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "command": command,
        "cwd": str(Path.cwd()),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "data_label": config.get("research", {}).get("data_label"),
        "mode": config.get("research", {}).get("mode"),
        "inputs": [rec(p, "input") for p in inputs],
        "outputs": [rec(p, "output") for p in outputs],
        "artifacts_required": [
            "research_protocol.md", "data_audit.md", "model_spec.md", "config.yaml",
            "trades.csv", "equity_curve.csv", "metrics.csv", "delta_curve.csv",
            "robustness_report.md", "conclusion.md", "baseline_lock.json",
            "delta_curve.meta.json", "run.log", "training_manifest.json", "params_snapshot.json",
            "events.csv", "ledger_reconciliation.json", "matching_calibration.csv",
            "matching_audit.csv", "comparison_lock.json", "cost_stress.csv",
        ],
    }
    (outdir / "io_index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    return index
