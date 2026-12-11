"""
tests/fixtures/builder.py —— 单元测试专用夹具

**这不是数据源，是测试夹具。** 产品代码永不调用它：
  * run.py 不 import 本模块
  * 没有 config 能指向它（产品只有 real 模式）
  * 它的唯一用途是让"管线测试"有一个已知结构的输入，验证代码路径没断

为什么测试还需要它：验证求解器/门控/回放的正确性必须有**已知真值**，
真实行情没有真值。这两件事不能互相替代。
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261104
BARS = 4380                 # 4h bar, ~2 年
MOMENTUM = 0.15             # 植入的正自相关，让趋势规则有边际


def build(outdir: Path) -> None:
    rng = np.random.default_rng(SEED)
    outdir.mkdir(parents=True, exist_ok=True)

    # ---- 价格：AR(1) 漂移 + 噪声，含波动率聚集 ----
    eps = rng.standard_normal(BARS)
    vol = np.empty(BARS)
    vol[0] = 0.010
    for t in range(1, BARS):
        vol[t] = 0.94 * vol[t - 1] + 0.06 * 0.010 + 0.0006 * abs(eps[t - 1])
    r = np.empty(BARS)
    r[0] = 0.010 * eps[0]
    for t in range(1, BARS):
        r[t] = 0.00004 + MOMENTUM * r[t - 1] + vol[t] * eps[t]
    close = 30000.0 * np.exp(np.cumsum(r))
    open_ = np.empty(BARS)
    open_[0] = close[0]
    open_[1:] = close[:-1] * (1 + rng.normal(0, 0.0004, BARS - 1))
    wick = np.abs(rng.normal(0, 1, BARS)) * vol * close * 0.6
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - wick
    mark = close * (1 + rng.normal(0, 0.00015, BARS))

    ts = pd.date_range("2023-01-01", periods=BARS, freq="4h", tz="UTC")

    # ---- 资金费：每 8h（每 2 根 bar）结算 ----
    funding_time = np.zeros(BARS, dtype=bool)
    funding_rate = np.zeros(BARS)
    for i in range(0, BARS, 2):
        funding_time[i] = True
        funding_rate[i] = 0.0001 * np.sin(i / 90.0) + rng.normal(0, 3e-5)

    bars = pd.DataFrame({
        "timestamp": ts, "open": open_, "high": high, "low": low,
        "close": close, "mark": mark,
        "funding_time": funding_time, "funding_rate": funding_rate,
    })
    bars.to_csv(outdir / "bars.csv", index=False)

    # ---- 冻结信号：MA(20) 上穿/下穿 MA(60)，反向交叉离场 ----
    s = pd.Series(close)
    fast, slow = s.rolling(20).mean(), s.rolling(60).mean()
    above = (fast > slow).to_numpy()
    atr = (pd.Series(high) - pd.Series(low)).rolling(24).mean().to_numpy()

    signals, pos_dir, entry_i = [], 0, None
    sid = 0
    for i in range(61, BARS):
        want = 1 if above[i] else -1
        if pos_dir == 0:
            if want != 0:
                pos_dir, entry_i = want, i
        elif want != pos_dir:
            sid += 1
            signals.append({
                "signal_id": f"S{sid:04d}",
                "generated_at_utc": ts[entry_i - 1].isoformat(),
                "direction": pos_dir,
                "planned_entry_at_utc": ts[entry_i].isoformat(),
                "exit_at_utc": ts[i].isoformat(),
                "entry_rule_id": "MA20_cross_MA60",
                "exit_rule_id": "MA20_reverse_cross",
                "stop_rule_id": "ATR24_x1.5",
                "stop_pct": float(1.5 * atr[entry_i] / close[entry_i])
                if np.isfinite(atr[entry_i]) else 0.02,
                "strategy_version": "demo-1.0.0",
                "symbol": "BTCUSDT",
                "contract_type": "linear_perpetual",
                "entry_index": int(entry_i),
            })
            pos_dir, entry_i = want, i
    if pos_dir != 0 and entry_i is not None:
        sid += 1
        signals.append({
            "signal_id": f"S{sid:04d}",
            "generated_at_utc": ts[entry_i - 1].isoformat(),
            "direction": pos_dir,
            "planned_entry_at_utc": ts[entry_i].isoformat(),
            "exit_at_utc": ts[-1].isoformat(),
            "entry_rule_id": "MA20_cross_MA60",
            "exit_rule_id": "MA20_reverse_cross",
            "stop_rule_id": "ATR24_x1.5",
            "stop_pct": 0.02,
            "strategy_version": "demo-1.0.0",
            "symbol": "BTCUSDT",
            "contract_type": "linear_perpetual",
            "entry_index": int(entry_i),
        })

    sig = pd.DataFrame(signals)
    sig.to_csv(outdir / "signals.csv", index=False)

    contract = {
        "symbol": "BTCUSDT", "multiplier": 1.0, "qty_step": 0.001,
        "min_qty": 0.001, "min_notional": 5.0, "leverage_cap": 10.0,
        "im_rate": 0.10, "mmr": 0.005, "fee_per_leg": 0.0004,
    }
    (outdir / "contract.json").write_text(json.dumps(contract, indent=2), encoding="utf-8")

    meta = {
        "label": "TEST_FIXTURE",
        "warning": "单元测试夹具，仅供验证代码路径，禁止用于任何研究结论",
        "seed": SEED, "n_bars": BARS, "freq": "4h",
        "start": ts[0].isoformat(), "end": ts[-1].isoformat(),
        "n_signals": len(sig),
        "strategy": "MA20/MA60 crossover, exit on reverse cross",
    }
    (outdir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print(f"bars={len(bars)} signals={len(sig)}")
    for fn in ["bars.csv", "signals.csv", "contract.json", "meta.json"]:
        h = hashlib.sha256((outdir / fn).read_bytes()).hexdigest()
        print(f"  {fn:16s} sha256={h[:16]}...")
