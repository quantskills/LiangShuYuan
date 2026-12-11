"""Shared time windows and frozen training labels."""
from __future__ import annotations

import hashlib
import json
import math
from bisect import bisect_left
from dataclasses import dataclass

import pandas as pd


def utc(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp):
        raise ValueError("缺少有效的 UTC 时间")
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def windows(experiment):
    result = tuple(tuple(utc(experiment[name][edge]) for edge in ("start", "end"))
                   for name in ("training_window", "validation_window", "final_test_interval"))
    train, val, test = result
    if not train[0] < train[1] <= val[0] < val[1] <= test[0] < test[1]:
        raise ValueError("训练、验证、测试必须使用顺序且互不重叠的半开区间")
    return result


@dataclass(frozen=True)
class TrainingLabel:
    signal_id: str | int
    signal_time: pd.Timestamp
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    available_at: pd.Timestamp
    x: float


def training_snapshot(unit, signals, window, embargo):
    start, end = window
    labels = []
    excluded = {}
    by_id = {trade["signal_id"]: trade for trade in unit}
    for signal in signals:
        sid = signal["signal_id"]
        trade = by_id.get(sid)
        if not start <= signal["signal_time"] < end:
            excluded[str(sid)] = "outside_training_signal_window"
        elif trade is None or trade.get("label_available_at") is None:
            excluded[str(sid)] = "no_settled_label"
        elif not math.isfinite(trade["x"]):
            excluded[str(sid)] = "nonfinite_return"
        elif trade["label_available_at"] >= end or trade["label_available_at"] + embargo > end:
            excluded[str(sid)] = "outside_label_cutoff"
        else:
            labels.append(TrainingLabel(sid, signal["signal_time"], trade["entry_time"],
                                        trade["exit_time"], trade["label_available_at"], trade["x"]))
    return tuple(sorted(labels, key=lambda t: (t.available_at, str(t.signal_id)))), excluded


def snapshot_digest(labels):
    data = [[str(t.signal_id), t.signal_time.isoformat(), t.entry_time.isoformat(),
             t.exit_time.isoformat(), t.available_at.isoformat(), t.x] for t in labels]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def stage_inputs(bars, signals, window):
    """An independent account admits decisions and entries in the same window."""
    start, end = window
    lo = bisect_left(bars["timestamp"], start)
    hi = bisect_left(bars["timestamp"], end)
    selected = [s for s in signals if start <= s["signal_time"] <= s["entry_time"] < end]
    return {key: values[lo:hi] for key, values in bars.items()}, selected
