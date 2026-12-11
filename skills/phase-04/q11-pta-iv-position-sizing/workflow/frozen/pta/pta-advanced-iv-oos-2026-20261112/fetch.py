from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from hashlib import sha256
import gzip
import json
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
START, END = "20260101", "20261101"
HOLIDAYS = (("20260101", "20260103"), ("20260215", "20260223"), ("20260404", "20260406"),
            ("20260501", "20260505"), ("20260619", "20260621"), ("20260925", "20260927"),
            ("20261001", "20261007"))
CALENDAR_NOTICE = "https://www.czce.com.cn/cn/gyjys/jysdt/ggytz/webinfo/2025/12/528a2b72a3c949ae88ee93391e1d6c0f.htm"


def calendar():
    first = date(2026, 1, 1)
    for index in range(365):
        today = first + timedelta(days=index)
        day = today.strftime("%Y%m%d")
        if today.weekday() < 5 and not any(a <= day <= b for a, b in HOLIDAYS):
            yield day


def download(request):
    day, kind = request
    url = f"https://www.czce.com.cn/cn/DFSStaticFiles/{kind}/2026/{day}/{kind}DataDaily.txt"
    path = ROOT / "raw/official" / f"{day}-{kind}.txt.gz"
    for attempt in range(4):
        try:
            data = gzip.decompress(path.read_bytes()) if path.exists() else urlopen(url, timeout=18).read()
            header, fields = data.decode("utf-8-sig").splitlines()[:2]
            assert f"{day[:4]}-{day[4:6]}-{day[6:]}" in header and "合约代码" in fields, (day, kind, header)
            if not path.exists():
                path.write_bytes(gzip.compress(data, mtime=0))
            return dict(day=day, kind=kind, url=url, sha256=sha256(data).hexdigest())
        except Exception:
            if attempt == 3:
                raise


def main():
    days = [day for day in calendar() if START <= day <= END]
    requests = [(day, kind) for day in days for kind in ("Option", "Future")]
    with ThreadPoolExecutor(max_workers=20) as pool:
        manifest = list(pool.map(download, requests))
    (ROOT / "raw/official_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"CZCE_2026_DATA_OK {len(days)} sessions {days[0]}–{days[-1]} {len(manifest)} files", flush=True)


if __name__ == "__main__":
    main()
