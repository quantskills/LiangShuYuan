"""Collect public evidence on the exchange files used by the frozen backtest."""
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, time, timezone
from email.utils import parsedate_to_datetime
import gzip
from hashlib import sha256
from http.client import HTTPException
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CLOCK = ROOT / "results/clock"
FROZEN = ROOT / "workflow/frozen/pta"
SHANGHAI = ZoneInfo("Asia/Shanghai")
HEADERS = ("Date", "Last-Modified", "ETag", "Content-Type", "Content-Length", "Age", "Via")


def request(url, method="GET"):
    entry = dict(url=url, method=method, checked_utc=datetime.now(timezone.utc).isoformat())
    try:
        with urlopen(Request(url, method=method), timeout=12) as response:
            entry.update(status=response.status, headers={key: response.headers[key] for key in HEADERS
                                                           if key in response.headers})
            return entry, response.read()
    except (OSError, ValueError, HTTPException) as exc:
        entry.update(status=getattr(exc, "code", None), error=str(exc))
        return entry, b""


def target(day, trade, sample, validation):
    year = int(day[:4])
    filename = f"{day}-Option.txt.gz"
    if year == 2025:
        frozen = FROZEN / "pta-trend-filter-iv-hv-2025-20261111/raw" / filename
    else:
        frozen = FROZEN / "pta-advanced-iv-oos-2026-20261112/raw/official" / filename
    url = f"https://www.czce.com.cn/cn/DFSStaticFiles/Option/{year}/{day}/OptionDataDaily.txt"
    method = "GET" if sample or validation else "HEAD"
    entry, content = request(url, method)
    for _ in range(2):
        if entry.get("status") == 200 and (method == "HEAD" or content):
            break
        retry, content = request(url, method)
        retry["prior_attempt"] = entry
        entry = retry
    cutoff = datetime.combine(datetime.strptime(trade, "%Y%m%d").date(), time(9), SHANGHAI)
    entry.update(iv_day=day, execution_day=trade, execution_cutoff=cutoff.isoformat())
    modified = entry.get("headers", {}).get("Last-Modified")
    if modified:
        local = parsedate_to_datetime(modified).astimezone(SHANGHAI)
        entry["modified_local"] = local.isoformat()
        entry["modified_before_cutoff"] = local < cutoff
    if content and entry["status"] == 200:
        entry["current_body_sha256"] = sha256(content).hexdigest()
        entry["matches_frozen_body"] = content == gzip.decompress(frozen.read_bytes())
    if sample:
        query = urlencode(dict(url=url, timestamp=cutoff.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")))
        archive_url = "https://archive.org/wayback/available?" + query
        check, body = request(archive_url)
        if check.get("status") != 200:
            retry, body = request(archive_url)
            retry["initial_attempt"] = check
            check = retry
        if body:
            try:
                check["response"] = json.loads(body)
                snapshot = check["response"].get("archived_snapshots", {}).get("closest")
                if snapshot:
                    captured = datetime.strptime(snapshot["timestamp"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
                    check["snapshot_before_cutoff"] = captured < cutoff
                    if captured < cutoff and snapshot.get("status") == "200":
                        archived = f'https://web.archive.org/web/{snapshot["timestamp"]}id_/{url}'
                        receipt, archive_body = request(archived)
                        receipt["body_sha256"] = sha256(archive_body).hexdigest()
                        receipt["matches_frozen_body"] = archive_body == gzip.decompress(frozen.read_bytes())
                        check["archived_body"] = receipt
            except (ValueError, KeyError, TypeError) as exc:
                check["parse_error"] = str(exc)
        entry["wayback"] = check
    return entry


def main():
    jobs = []
    samples = {"20250108", "20250324", "20250610", "20251215", "20251230", "20260123",
               "20260305", "20260506", "20260713", "20260915", "20261028"}
    for year in (2025, 2026):
        with (ROOT / f"results/reference/{year}/IV.csv").open() as file:
            for row in csv.DictReader(file):
                if row["iv"]:
                    jobs.append((row["iv_date"], row["date"], row["iv_date"] in samples, year == 2026))
    with ThreadPoolExecutor(max_workers=10) as pool:
        entries = list(pool.map(lambda job: target(*job), jobs))
    (CLOCK / "http-audit.json").write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
    print(f"Clock requests saved: {len(entries)} ({sum('wayback' in e for e in entries)} body/archive samples)")


if __name__ == "__main__":
    main()
