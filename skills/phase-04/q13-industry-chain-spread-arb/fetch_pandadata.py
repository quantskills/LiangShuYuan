"""Fetch real DCE quotes and audit fundamental-data availability through PandaData."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys
from time import perf_counter

import pandas as pd
import panda_data
from importlib.metadata import version


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data"
FIELDS = ["date", "symbol", "close", "high", "low", "volume", "open_interest",
          "day_session_open", "limit_up", "limit_down", "settlement"]
CATALOG_FIELDS = ["symbol", "listed_date", "last_trade_date", "contract_multiplier"]


def write_parquet(frame, path):
    temp = path.with_suffix(".parquet.part")
    frame.to_parquet(temp, index=False)
    temp.replace(path)


def fetch(method, args, filename, required=(), allow_empty=False):
    path = RAW / filename
    started = perf_counter()
    log = {"time": datetime.now().astimezone().isoformat(), "method": method, "args": args,
           "sdk": version("panda_data"), "output": filename}
    try:
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            frame = getattr(panda_data, method)(**args)
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("Unexpected return type")
        if frame.empty and not allow_empty:
            raise ValueError("Required data empty")
        if not frame.empty and not set(required).issubset(frame):
            raise ValueError("Missing required fields")
        if not frame.empty and "date" in frame:
            frame["date"] = pd.to_datetime(frame["date"].astype(str), format="mixed", errors="raise")
            if not frame["date"].between(pd.Timestamp(args["start_date"]), pd.Timestamp(args["end_date"])).all():
                raise ValueError("Date beyond requested range")
            for key in ("symbol", "underlying_symbol"):
                if key in frame and key in args:
                    if not frame[key].isin(args[key]).all() or frame.duplicated(["date", key]).any():
                        raise ValueError("Unexpected identifier or duplicate natural key")
            frame = frame.sort_values("date").reset_index(drop=True)
        write_parquet(frame, path)
        log.update(rows=len(frame), fields=list(frame), sha256=sha256(path.read_bytes()).hexdigest())
        if not frame.empty and "date" in frame:
            log.update(first=frame.date.min().date().isoformat(), last=frame.date.max().date().isoformat())
        print(f"{method} → {filename}: {len(frame)} records", flush=True)
    except Exception as error:
        log["error_type"] = type(error).__name__
        print(f"{method} → {filename}: {log['error_type']}", flush=True)
        if not allow_empty:
            raise SystemExit(f"Required request failed: {filename} ({type(error).__name__})") from None
    finally:
        log["seconds"] = round(perf_counter() - started, 3)
        with (RAW / "pandadata_calls.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(log, ensure_ascii=False) + "\n")


def load_catalog(source):
    catalog = pd.read_parquet(source, columns=CATALOG_FIELDS)
    mask = catalog.symbol.str.fullmatch(r"[BYM]\d{2}(01|05|09)\.DCE")
    catalog = catalog.loc[mask].copy()
    for col in ("listed_date", "last_trade_date"):
        catalog[col] = pd.to_datetime(catalog[col])
    catalog = catalog[catalog.listed_date.le("2025-12-31") & catalog.last_trade_date.ge("2017-01-01")]
    if catalog.symbol.duplicated().any() or not catalog.contract_multiplier.eq(10).all():
        raise ValueError("Contract directory requires reconciliation")
    return catalog.sort_values("symbol").reset_index(drop=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-catalog", type=Path, default=ROOT.parent /
                        "任务四：跨品种套利的实证验证/data_store/futures_history/prepared_20261118/canonical/contract_detail.parquet")
    args = parser.parse_args()
    print(sys.executable, flush=True)
    if sys.version_info[:2] != (3, 12) or Path(sys.executable).resolve() != Path(r"D:\Anaconda3\envs\quantworld\python.exe").resolve():
        raise SystemExit("Run with the quantworld Python 3.12 interpreter")
    if not all(os.getenv(k) for k in ("PANDA_DATA_USERNAME", "PANDA_DATA_PASSWORD")):
        raise SystemExit("PandaData environment credentials unavailable in this process")
    RAW.mkdir(exist_ok=True)
    catalog_path = RAW / "contract_catalog.parquet"
    if catalog_path.exists():
        catalog = pd.read_parquet(catalog_path)
        if not catalog.equals(load_catalog(args.source_catalog)):
            raise SystemExit("Cached contract catalog differs from the supplied source")
    else:
        catalog = load_catalog(args.source_catalog)
        write_parquet(catalog, catalog_path)
        (RAW / "catalog_source.json").write_text(json.dumps({
            "source": str(args.source_catalog.resolve()), "rows": len(catalog),
            "upstream_sha256": sha256(args.source_catalog.read_bytes()).hexdigest(),
            "snapshot_sha256": sha256(catalog_path.read_bytes()).hexdigest(),
            "description": "PandaData contract directory from frozen sibling research snapshot"
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            panda_data.init_token(username=os.environ["PANDA_DATA_USERNAME"],
                                  password=os.environ["PANDA_DATA_PASSWORD"])
    except Exception as error:
        raise SystemExit(f"PandaData initialization failed: {type(error).__name__}") from None
    for year in range(2017, 2026):
        start, end = f"{year}0101", f"{year}1231"
        valid = catalog.listed_date.le(pd.Timestamp(end)) & catalog.last_trade_date.ge(pd.Timestamp(start))
        filename = f"quotes_{year}.parquet"
        if not (RAW / filename).exists():
            fetch("get_future_daily", {"symbol": catalog.loc[valid, "symbol"].tolist(),
                  "start_date": start, "end_date": end, "fields": FIELDS}, filename, FIELDS)
    for start, end in (("20170101", "20201231"), ("20210101", "20221231"), ("20230101", "20251231")):
        for method, key, symbols, label in (
            ("get_future_inventory", "symbol", ["Y", "M"], "inventory"),
            ("get_future_warehouse_receipt", "underlying_symbol", ["Y", "M"], "warehouse"),
            ("get_future_spot_profit", "underlying_symbol", ["B", "Y", "M"], "spot_profit"),
        ):
            filename = f"{label}_{start}_{end}.parquet"
            if not (RAW / filename).exists():
                fetch(method, {key: symbols, "start_date": start, "end_date": end}, filename, allow_empty=True)


if __name__ == "__main__":
    main()
