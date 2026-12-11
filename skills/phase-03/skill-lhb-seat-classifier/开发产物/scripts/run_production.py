# -*- coding: utf-8 -*-
"""
生产运行器：按月分批拉龙虎榜明细 → 席位识别 → 行情拉取 → 策略回测 → 落盘。

为什么要按月分批：get_lhb_detail 全市场一次拉跨月会因响应过大断流
（IncompleteRead），单月稳定。故按自然月循环拉取后合并。

用法：
  python run_production.py --start 20260501 --end 20260914
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backtest as BT
import datasource as DS
import signal_logic as SL
from render import render_backtest_html, render_html

ROOT = Path(__file__).resolve().parents[2]
PROD = ROOT / "生产产物"


def _month_ranges(start: str, end: str) -> list[tuple[str, str]]:
    """把日期区间切成自然月。"""
    s = pd.to_datetime(start)
    e = pd.to_datetime(end)
    out = []
    cur = s
    while cur <= e:
        nxt = (cur + pd.offsets.MonthEnd(0))
        seg_end = min(nxt, e)
        out.append((cur.strftime("%Y%m%d"), seg_end.strftime("%Y%m%d")))
        cur = nxt + pd.Timedelta(days=1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="20260501")
    ap.add_argument("--end", default="20260914")
    ap.add_argument("--no-backtest", action="store_true")
    args = ap.parse_args()

    print("=" * 64)
    print(f"龙虎榜席位识别 + 策略回测 | {args.start} ~ {args.end}")
    print("=" * 64)

    # 1) 按月拉明细（整月失败自动拆半月重试）
    pd_api = DS.init_auth()
    frames = []

    def _pull(ms, me):
        """整月拉取，失败则拆半月重试。返回 (buy, sell)。"""
        try:
            return DS.fetch_lhb_detail(ms, me, "buy", pd_api), DS.fetch_lhb_detail(ms, me, "sell", pd_api)
        except Exception:  # noqa: BLE001
            mid = (pd.to_datetime(ms) + pd.Timedelta(days=14)).strftime("%Y%m%d")
            if mid <= ms:  # 已是最小粒度
                raise
            b1 = DS.fetch_lhb_detail(ms, mid, "buy", pd_api)
            s1 = DS.fetch_lhb_detail(ms, mid, "sell", pd_api)
            b2 = DS.fetch_lhb_detail((pd.to_datetime(mid) + pd.Timedelta(days=1)).strftime("%Y%m%d"), me, "buy", pd_api)
            s2 = DS.fetch_lhb_detail((pd.to_datetime(mid) + pd.Timedelta(days=1)).strftime("%Y%m%d"), me, "sell", pd_api)
            return pd.concat([b1, b2], ignore_index=True), pd.concat([s1, s2], ignore_index=True)

    for ms, me in _month_ranges(args.start, args.end):
        try:
            buy, sell = _pull(ms, me)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] {ms}~{me} 拉取失败: {str(exc)[:80]}")
            continue
        if not buy.empty:
            frames.append(buy)
        if not sell.empty:
            frames.append(sell)
        print(f"  {ms}~{me}: 买 {len(buy)} 卖 {len(sell)}")
    if not frames:
        print("无明细数据，退出。")
        return
    detail = pd.concat(frames, ignore_index=True)
    print(f"总席位明细 {len(detail)} 行，去重股票 {detail['symbol'].nunique()}，"
          f"交易日 {detail['date'].nunique()}")

    # 2) 席位识别 + 聚合
    pool = SL.build_pool(detail)
    print(f"个股面板 {len(pool)} 股次")
    out = SL.to_standard_output(pool)
    summary = SL.summarize(out)
    print(f"summary={summary}")

    # 3) 回测
    bt_result = None
    if not args.no_backtest and not pool.empty:
        symbols = pool["symbol"].dropna().unique().tolist()
        dmin = pd.to_datetime(pool["date"]).min()
        dmax = pd.to_datetime(pool["date"]).max()
        px_start = (dmin - pd.Timedelta(days=40)).strftime("%Y%m%d")
        px_end = (dmax + pd.Timedelta(days=45)).strftime("%Y%m%d")
        print(f"拉取行情 {len(symbols)} 只，{px_start}~{px_end} ...")
        daily = DS.fetch_daily_batched(symbols, px_start, px_end, batch=150, pd_api=pd_api)
        print(f"行情 {len(daily)} 行")
        if not daily.empty:
            bt_result = BT.run_backtest(pool, daily)
            print(BT.backtest_report_text(bt_result))

    # 4) 落盘
    PROD.mkdir(parents=True, exist_ok=True)
    out.to_parquet(PROD / "数据库.parquet", index=False)
    render_html(out, PROD / "sample_dashboard.html")
    if bt_result:
        render_backtest_html(bt_result, PROD / "回测报告.html")
        (PROD / "回测报告.txt").write_text(BT.backtest_report_text(bt_result), encoding="utf-8")
    print(f"\n✅ 完成 → {PROD}")


if __name__ == "__main__":
    main()
