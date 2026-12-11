#!/usr/bin/env python3
"""
audit_data.py —— 真实数据审计（只检查，不回测、不出结论）

在你把数据丢进回测之前，先回答一个问题：这份数据能不能用？

    python3 audit_data.py --config ../assets/config.research.yaml
    python3 audit_data.py --data ../data/mine --config ../assets/config.research.yaml

输出：
  PASS      可以进入研究
  PARTIAL   可以跑，但有已知局限（会写进 data_audit.md）
  FAIL      不许跑，逐条列出修法

退出码：0 PASS / 1 PARTIAL / 2 FAIL / 3 配置或文件错误
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sizing.checks import REQUIRED_BAR_COLS, REQUIRED_SIGNAL_COLS, data_gate, validate_config  # noqa: E402
from sizing.report import sha256  # noqa: E402


def load(cfg: dict, root: Path):
    sig_path = root / cfg["strategy"]["frozen_signals_path"]
    ddir = sig_path.parent
    bars = pd.read_csv(ddir / "bars.csv")
    bars["timestamp"] = pd.to_datetime(bars["timestamp"], utc=True)
    sig = pd.read_csv(sig_path)
    contract = None
    if (ddir / "contract.json").exists():
        import json
        contract = json.loads((ddir / "contract.json").read_text(encoding="utf-8"))
    return bars, sig, contract, ddir


def describe(bars: pd.DataFrame, sig: pd.DataFrame, contract: dict | None) -> list[str]:
    out = []
    ts = pd.to_datetime(bars["timestamp"], utc=True)
    span = (ts.max() - ts.min()).total_seconds() / 86400.0
    freq = ts.diff().median().total_seconds() / 60.0 if len(ts) > 2 else float("nan")
    out.append(f"区间      {ts.min():%Y-%m-%d} → {ts.max():%Y-%m-%d}  ({span:.0f} 天)")
    out.append(f"bar 数    {len(bars):,}   中位间隔 {freq:.0f} 分钟")
    out.append(f"信号数    {len(sig):,}")
    out.append(f"标的      {contract.get('symbol', '?') if contract else '?'}  "
               f"乘数 {contract.get('multiplier', '?') if contract else '?'}")
    out.append(f"资金费    结算 {int(bars['funding_time'].astype(bool).sum()):,} 次")
    dev = (bars["mark"].astype(float) / bars["close"].astype(float) - 1)
    out.append(f"标记价    与收盘价偏离 中位 {dev.median():+.4%} / 99.9% 分位 {dev.abs().quantile(0.999):.4%}")
    ent = pd.to_datetime(sig["planned_entry_at_utc"], utc=True)
    out.append(f"信号覆盖  {ent.min():%Y-%m-%d} → {ent.max():%Y-%m-%d}")
    return out


def coverage(bars: pd.DataFrame, sig: pd.DataFrame) -> list[str]:
    """信号有多少落在行情内、多少跨缺口。"""
    out = []
    ts = pd.to_datetime(bars["timestamp"], utc=True).reset_index(drop=True)
    ent = pd.to_datetime(sig["planned_entry_at_utc"], utc=True)
    inside = ((ent >= ts.min()) & (ent <= ts.max())).sum()
    out.append(f"行情内信号 {inside}/{len(sig)} ({inside/len(sig):.1%})")

    if "exit_at_utc" in sig.columns:
        ext = pd.to_datetime(sig["exit_at_utc"], utc=True)
        ok = ((ext >= ts.min()) & (ext <= ts.max())).sum()
        out.append(f"行情内出场 {ok}/{len(sig)} ({ok/len(sig):.1%})")

    d = ts.diff().dt.total_seconds().to_numpy()
    d = d[~np.isnan(d)]
    med = float(np.median(d)) if d.size else 0.0
    if med > 0 and d.size:
        n_gap = int((d > med * 6).sum())
        if n_gap:
            out.append(f"行情缺口   {n_gap} 处，最大间隔 "
                       f"{d.max()/3600:.1f}h（中位 {med/3600:.2f}h）")
        else:
            out.append(f"行情缺口   无（中位间隔 {med/3600:.2f}h，最大 {d.max()/3600:.2f}h）")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--data", default=None, help="覆盖 signals 路径所在目录")
    ap.add_argument("--root", type=Path, help="指定包含 assets/schema 的技能目录")
    a = ap.parse_args()

    cfg_path = Path(a.config).resolve()
    root = (a.root.resolve() if a.root else next(
        (p for p in cfg_path.parents if (p / "assets/schema/config.schema.json").is_file()), None
    ))
    if root is None:
        print("ERROR: 找不到项目根目录（含 assets/schema/config.schema.json）")
        return 3

    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["_root"] = str(root)
    if a.data:
        cfg["strategy"]["frozen_signals_path"] = str(
            (Path(a.data) / "signals.csv").resolve())

    schema = root / "assets/schema/config.schema.json"
    if not schema.exists():
        print(f"ERROR: schema 不存在 {schema}")
        return 3
    errs = validate_config(cfg, schema)
    if errs:
        print("配置校验失败：")
        for e in errs:
            print("  -", e)
        print("\n这是预期行为：本工具只接受真实数据，字段不填全不会跑。")
        return 2

    try:
        bars, sig, contract, ddir = load(cfg, root)
    except FileNotFoundError as e:
        print(f"ERROR: 输入文件缺失 -> {e}")
        print("  需要同目录下四个文件: bars.csv / signals.csv / contract.json / meta.json")
        return 3

    print("=" * 66)
    print(" 数据审计")
    print("=" * 66)
    print("\n[概况]")
    for line in describe(bars, sig, contract):
        print("  " + line)

    print("\n[覆盖]")
    for line in coverage(bars, sig):
        print("  " + line)

    status, notes = data_gate(cfg, sig, bars, root)
    print(f"\n[Data Gate] {status}")
    if notes:
        for n in notes:
            print("  -", n)
    else:
        print("  - 无异常")

    if contract:
        print("\n[合约参数]")
        for k in ["multiplier", "qty_step", "min_qty", "min_notional",
                  "leverage_cap", "im_rate", "mmr", "fee_per_leg"]:
            print(f"  {k:14s} {contract.get(k)}")

    unit = "账户币种/手/边" if cfg["costs"]["fee_basis"] == "contract" else "成交名义额比率/边"
    print(f"  手续费参数     {cfg['costs']['fee_per_leg']} {unit}")
    print("\n" + "=" * 66)
    verdict = {"PASS": ("PASS：可以进入研究", 0),
               "PARTIAL": ("PARTIAL：可以跑，但上述局限会写进 data_audit.md", 1),
               "FAIL": ("FAIL：不许跑，先修上面的问题", 2)}[status]
    print(" 结果:", verdict[0])
    print("=" * 66)
    return verdict[1]


if __name__ == "__main__":
    sys.exit(main())
