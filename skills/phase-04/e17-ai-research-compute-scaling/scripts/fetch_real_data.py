#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 PandaData 拉取真实行情快照（仅用有权限接口：个股日线 + 指数日线）。

密码走环境变量 PANDA_PWD，token 仅内存，数据落地为 data/real_snapshot.json。
产出带来源标注与拉取时间戳，可复核。
"""
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import panda_client as p

# 股票池：覆盖面广的大盘蓝筹（真实代码）
STOCKS = ["000651.SZ", "000001.SZ", "600519.SH", "600036.SH", "000858.SZ",
          "601318.SH", "000333.SZ", "600030.SH", "002415.SZ", "601899.SH"]
INDEX = ["000300.SH"]  # 沪深300
START, END = "20230101", "20241231"


def rows_to_list(d):
    if d.get("format") == "parquet":
        return d["data"]
    return d.get("data", [])


def main():
    p.login()
    print("[AUTH] OK")
    snap = {
        "source": "PandaData (pandaaiquant.com) 真实接口",
        "method": {"stocks": "getStockDaily", "index": "getIndexDaily"},
        "fetched_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "range": [START, END],
        "account_perm_note": "财报/资金流接口无权限(200103)，仅行情/指数可用",
        "stocks": {},
        "index": {},
    }
    for sym in STOCKS:
        try:
            d = p.get_stock_daily([sym], START, END)
            rows = rows_to_list(d)
            snap["stocks"][sym] = rows
            print(f"  {sym}: {len(rows)} rows" + (f" (code={d.get('code')})" if d.get('code') not in ('200',None) else ""))
        except Exception as e:
            print(f"  {sym}: ERR {type(e).__name__} {str(e)[:50]}")
    for sym in INDEX:
        try:
            d = p.get_index_daily([sym], START, END)
            rows = rows_to_list(d)
            snap["index"][sym] = rows
            print(f"  INDEX {sym}: {len(rows)} rows")
        except Exception as e:
            print(f"  INDEX {sym}: ERR {e}")

    out = __import__('pathlib').Path(__file__).resolve().parents[1] / "data" / "real_snapshot.json"
    out.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    print(f"[SNAP] 写入 {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
