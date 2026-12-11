"""fetch_rates - on-demand, provenance-honest retrieval for the rates dashboard.

Three independent official sources, each fetched only when a run needs it:

1. ChinaBond fitted YTM curve (中债国债收益率曲线(到期))
   POST https://yield.chinabond.com.cn/cbweb-mn/yc/searchYc
   ~505 officially fitted nodes. This is a DAILY PUBLISHED CURVE, not an intraday
   real-time feed: the publish date is in ``workTime`` and the intraday quote time is
   simply not published by this endpoint.

2. CFFEX deliverable basket + conversion factor
   http://www.cffex.com.cn/sj/jgsj/jgqsj/index_6882.csv  (GBK, all contracts)
   The CF is ALWAYS the exchange-published value. It is never recomputed here.

3. Chinamoney interbank quote + bond static terms
   CbtPri         -> latest traded clean price, YTM, and per-bond ``showDate``
   BondDetailInfo -> issue/maturity dates, coupon, coupon frequency
   Per-bond ``showDate`` differs across bonds: this is the whole reason the snapshot
   freshness must stay per-bond instead of being flattened into one timestamp.

Every payload is written to ``raw/`` unmodified and normalised into ``data/`` with the
three distinct time fields the analysis needs and must not confuse:
  publish_date  - the source's own business date for the data
  quote_time    - the source's per-record observation time, when it publishes one
  fetched_at    - when this process made the request
An unavailable value is ``None`` with the reason recorded. Nothing is estimated.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

__all__ = [
    "SourceError", "SourceResult", "TREASURY_CURVE_ID", "PRODUCTS",
    "fetch_curve", "fetch_basket", "fetch_quotes", "fetch_bond_terms",
    "write_curve_files", "write_basket_file", "write_quote_files",
    "utc_now", "local_now",
]

TREASURY_CURVE_ID = "2c9081e50a2f9606010a3068cae70001"
CURVE_URL = "https://yield.chinabond.com.cn/cbweb-mn/yc/searchYc"
BASKET_URL = "http://www.cffex.com.cn/sj/jgsj/jgqsj/index_6882.csv"
QUOTE_URL = "https://www.chinamoney.com.cn/ags/ms/cm-u-md-bond/CbtPri"
DETAIL_URL = "https://www.chinamoney.com.cn/ags/ms/cm-u-bond-md/BondDetailInfo"

# Contract multiplier = face value / 100. CFFEX treasury futures carry a 2,000,000
# CNY face for TS and 1,000,000 for TF/T/TL, so the multiplier is 20000 / 10000.
PRODUCTS = {
    "TS": {"face_value_cny": 2_000_000.0, "multiplier": 20000.0,
           "deliverable": "可交割券以本次中金所该月份官方篮子为准"},
    "TF": {"face_value_cny": 1_000_000.0, "multiplier": 10000.0,
           "deliverable": "可交割券以本次中金所该月份官方篮子为准"},
    "T": {"face_value_cny": 1_000_000.0, "multiplier": 10000.0,
          "deliverable": "可交割券以本次中金所该月份官方篮子为准"},
    "TL": {"face_value_cny": 1_000_000.0, "multiplier": 10000.0,
           "deliverable": "可交割券以本次中金所该月份官方篮子为准"},
}

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


class SourceError(RuntimeError):
    """A source request failed. ``kind`` separates empty data from a real failure."""

    def __init__(self, source: str, kind: str, detail: str):
        super().__init__(f"{source}: {kind}: {detail}")
        self.source = source
        self.kind = kind            # "empty" | "fail" | "shape"
        self.detail = detail


class SourceResult(dict):
    """A fetched payload plus the provenance needed to cite it honestly."""

    @property
    def ok(self) -> bool:
        return self["status"] == "ok"


def utc_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def local_now() -> tuple[str, str]:
    """(local ISO with offset, Asia/Shanghai clock) for the fetch timestamp."""
    here = datetime.now().astimezone()
    return here.isoformat(timespec="seconds"), here.strftime("%Y-%m-%d %H:%M:%S %Z")


def _post(url: str, payload: dict, referer: str, timeout: float,
          retries: int) -> bytes:
    body = urllib.parse.urlencode(payload).encode()
    headers = {
        "User-Agent": _UA,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": referer,
        "Origin": "https://www.chinamoney.com.cn",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "X-Requested-With": "XMLHttpRequest",
    }
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last = exc
            # Retry only transient server-side failures; a 4xx is a caller problem.
            if exc.code < 500:
                raise SourceError("http", "fail", f"{url}: HTTP {exc.code}") from exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
        except (urllib.error.URLError, socket.timeout, ssl.SSLError, OSError) as exc:
            last = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise SourceError("http", "fail", f"{url} after {retries} attempts: {last}")


def _get(url: str, timeout: float, retries: int, encoding: str = "gbk") -> str:
    headers = {"User-Agent": _UA,
               "Referer": "http://www.cffex.com.cn/"}
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return raw if encoding is None else raw.decode(encoding, errors="replace")
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code < 500:
                raise SourceError("http", "fail", f"{url}: HTTP {exc.code}") from exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
        except (urllib.error.URLError, socket.timeout, ssl.SSLError, OSError) as exc:
            last = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise SourceError("http", "fail", f"{url} after {retries} attempts: {last}")


# --------------------------------------------------------------------------- #
# 1. ChinaBond fitted treasury curve
# --------------------------------------------------------------------------- #
def fetch_curve(publish_date: str | None = None, *, timeout: float = 30.0,
                retries: int = 3) -> SourceResult:
    """Fetch the official fitted treasury curve for one publishing business date.

    ``publish_date=None`` asks the endpoint for whatever it currently serves. The
    returned ``publish_date`` is the source's own ``workTime``, NOT the local clock:
    if ChinaBond serves a stale curve, the record shows the stale date rather than
    today's date wearing a fresh timestamp.
    """
    payload = {
        "xyzSelect": "txy",
        "workTimes": publish_date or "",
        "dxbj": "0",
        "qxll": "0",
        "yqqxN": "N",
        "yqqxK": "K",
        "ycDefIds": TREASURY_CURVE_ID,
        "locale": "zh_CN",
    }
    fetched_at, fetched_local = local_now()
    try:
        raw = _post(CURVE_URL, payload,
                    "https://yield.chinabond.com.cn/cbweb-mn/yield_main?locale=zh_CN",
                    timeout, retries)
    except SourceError as exc:
        return SourceResult(status=exc.kind, source="chinabond_curve",
                            publish_date=publish_date, fetched_at=fetched_at,
                            fetched_at_local=fetched_local, error=exc.detail,
                            tenor_count=0, tenors=[], yields_pct=[])

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return SourceResult(status="shape", source="chinabond_curve",
                            publish_date=publish_date, fetched_at=fetched_at,
                            fetched_at_local=fetched_local,
                            error=f"unparsable body: {exc}", tenor_count=0,
                            tenors=[], yields_pct=[])

    if not isinstance(parsed, list) or not parsed:
        return SourceResult(status="empty", source="chinabond_curve",
                            publish_date=publish_date, fetched_at=fetched_at,
                            fetched_at_local=fetched_local,
                            error="endpoint returned an empty list for this date",
                            tenor_count=0, tenors=[], yields_pct=[])

    node = parsed[0]
    tenors, yields = [], []
    for point in node.get("seriesData") or []:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        t, y = point[0], point[1]
        if t is None or y is None:
            continue
        tenors.append(float(t))
        yields.append(float(y))
    if len(tenors) < 3:
        return SourceResult(status="empty", source="chinabond_curve",
                            publish_date=node.get("workTime") or publish_date,
                            fetched_at=fetched_at, fetched_at_local=fetched_local,
                            error=f"only {len(tenors)} usable nodes",
                            tenor_count=len(tenors), tenors=tenors, yields_pct=yields)

    return SourceResult(
        status="ok", source="chinabond_curve",
        publish_date=str(node.get("workTime") or publish_date or ""),
        curve_name=node.get("ycDefName"),
        quote_time=None,
        quote_time_note=("ChinaBond publishes a daily fitted curve; this endpoint "
                         "exposes no intraday quote instant"),
        fetched_at=fetched_at, fetched_at_local=fetched_local,
        error=None, tenor_count=len(tenors), tenors=tenors, yields_pct=yields,
        raw_json=parsed,
    )


def resolve_latest_publish_date(*, start: str | None = None, max_lookback: int = 10,
                                timeout: float = 30.0, retries: int = 3) -> SourceResult:
    """Find the newest publishing business date ChinaBond actually serves.

    The endpoint answers an unpublished or non-business date with a 200 and an empty
    list, so "empty" and "failed" must be handled differently: empty means try an
    earlier date, failure means stop and report the failure. The return value carries
    every date tried so the lookback is auditable rather than a silent assumption that
    today is published.
    """
    from datetime import date as _date, timedelta as _timedelta

    fetched_at, fetched_local = local_now()
    anchor = _date.fromisoformat(start) if start else datetime.now().date()
    tried = []
    for step in range(max_lookback + 1):
        day = anchor - _timedelta(days=step)
        iso = day.isoformat()
        result = fetch_curve(iso, timeout=timeout, retries=retries)
        tried.append({"publish_date": iso,
                      "weekday": day.strftime("%a"),
                      "status": result["status"],
                      "tenor_count": result.get("tenor_count", 0)})
        if result.ok:
            result["lookback_tried"] = tried
            result["lookback_attempts"] = step + 1
            return result
        if result["status"] != "empty":
            result["lookback_tried"] = tried
            result["lookback_attempts"] = step + 1
            return result
    return SourceResult(
        status="empty", source="chinabond_curve", publish_date=None,
        fetched_at=fetched_at, fetched_at_local=fetched_local,
        error=f"no published curve in {max_lookback + 1} calendar days from {anchor}",
        tenor_count=0, tenors=[], yields_pct=[], lookback_tried=tried,
        lookback_attempts=len(tried))


def write_curve_files(result: SourceResult, raw_dir, data_dir) -> dict:
    """Persist one curve response as raw JSON plus a normalised CSV."""
    if not result.ok:
        return {"written": False, "reason": f"status={result['status']}"}
    stamp = result["publish_date"].replace("-", "")
    raw_path = raw_dir / f"chinabond_yc_gz_{stamp}.json"
    raw_path.write_text(json.dumps(result["raw_json"], ensure_ascii=False, indent=1),
                        encoding="utf-8")
    csv_path = data_dir / f"chinabond_treasury_curve_{stamp}.csv"
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["workTime", "tenor_year", "yield_pct", "source", "local_recorded_at"])
        for t, y in zip(result["tenors"], result["yields_pct"]):
            w.writerow([result["publish_date"], f"{t:.6f}".rstrip("0").rstrip("."),
                        f"{y:.6f}".rstrip("0").rstrip("."),
                        "chinabond_searchYc", result["fetched_at"]])
    return {"written": True, "raw": str(raw_path), "csv": str(csv_path),
            "rows": len(result["tenors"])}


# --------------------------------------------------------------------------- #
# 2. CFFEX deliverable basket
# --------------------------------------------------------------------------- #
def decode_official_csv(raw: bytes):
    """Strict UTF-8/BOM first, GB18030 fallback; no lossy replacement decoding."""
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise SourceError('cffex_basket', 'shape', 'CSV is neither strict UTF-8 nor GB18030')


def parse_basket(text):
    parsed = []
    for r in csv.reader(io.StringIO(text)):
        if len(r) < 7:
            continue
        fullname, code_ib, code_sh, code_sz, mrty, coupon, cf = r[:7]
        cf_value = _num(cf)
        if not code_ib or cf_value is None or cf_value <= 0:
            continue
        parsed.append({
            'bond_fullname': fullname.strip(), 'code_ib': code_ib.strip(),
            'code_sh': code_sh.strip(), 'code_sz': code_sz.strip(),
            'basket_maturity_date': mrty.strip(), 'basket_coupon_rate_pct': _num(coupon),
            'conversion_factor': cf_value,
            'contract': r[7].strip() if len(r)>7 else '',
            'product': r[8].strip() if len(r)>8 else '',
        })
    return parsed


def fetch_basket(*, timeout=30.0, retries=3):
    """Official CF and original response bytes; encoding is independently detected."""
    fetched_at, fetched_local = local_now()
    try:
        raw = _get(BASKET_URL, timeout, retries, encoding=None)
        text, encoding = decode_official_csv(raw)
        parsed = parse_basket(text)
    except SourceError as exc:
        return SourceResult(status=exc.kind, source='cffex_basket', fetched_at=fetched_at,
                            fetched_at_local=fetched_local, error=exc.detail, rows=[])
    return SourceResult(status='ok' if parsed else 'empty', source='cffex_basket',
        publish_date=None, quote_time_note='basket has no publication-date column; retrieval time only',
        fetched_at=fetched_at, fetched_at_local=fetched_local,
        error=None if parsed else 'basket CSV had no usable rows', rows=parsed,
        raw_text=text, raw_bytes=raw, response_encoding=encoding)


def write_basket_file(result, raw_dir, data_dir):
    if not result.ok:
        return {'written': False, 'reason': f"status={result['status']}"}
    stamp = datetime.now().strftime('%Y%m%d')
    raw_path = raw_dir / f'cffex_kjggzxx_index_6882_{stamp}.csv'
    raw_path.write_bytes(result['raw_bytes'])
    csv_path = data_dir / 'cffex_deliverable_cf.csv'
    cols = ['bond_fullname','code_ib','code_sh','code_sz','basket_maturity_date',
            'basket_coupon_rate_pct','conversion_factor','contract','product','local_recorded_at']
    with csv_path.open('w',encoding='utf-8',newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        writer.writeheader()
        for row in result['rows']:
            writer.writerow(dict(row, local_recorded_at=result['fetched_at']))
    return {'written': True, 'raw': str(raw_path), 'csv': str(csv_path), 'rows':len(result['rows'])}


def parse_futures_daily(text: str, contracts=()) -> dict:
    """Parse official CFFEX rows; retain the response's own trading day."""
    import math
    import xml.etree.ElementTree as ET
    selected = set(contracts)
    rows = []
    root = ET.fromstring(text)
    for node in root.findall(".//dailydata"):
        fields = {c.tag.lower(): (c.text or "").strip() for c in node}
        code = fields.get("instrumentid", "")
        product = fields.get("productid", "")
        if (selected and code not in selected) or (not selected and product not in PRODUCTS):
            continue
        px = _num(fields.get("closeprice"))
        day = fields.get("tradingday", "")
        if px is None or not math.isfinite(px) or px <= 0:
            continue
        try:
            day = datetime.strptime(day.replace("-", ""), "%Y%m%d").date().isoformat()
        except ValueError:
            continue
        rows.append({"contract": code, "product": product, "close": px,
                     "publish_date": day, "volume": _num(fields.get("volume")),
                     "open_interest": _num(fields.get("openinterest"))})
    days = {r["publish_date"] for r in rows}
    if len(days) != 1:
        raise ValueError(f"expected one CFFEX trading day, found {sorted(days)}")
    return {"rows": rows, "publish_date": next(iter(days))}


def fetch_futures_daily(contracts=(), *, start=None, max_lookback=5,
                        timeout=15.0) -> SourceResult:
    """Finite daily lookback using the existing HTTP getter; never mask a failure."""
    from datetime import date, timedelta
    import xml.etree.ElementTree as ET
    day = date.fromisoformat(start) if start else date.today()
    fetched_at, local = local_now()
    attempts = []
    for offset in range(max_lookback):
        target = day - timedelta(days=offset)
        url = f"http://www.cffex.com.cn/sj/hqsj/rtj/{target:%Y%m}/{target:%d}/index.xml"
        try:
            text = _get(url, timeout, 1, encoding="utf-8")
            parsed = parse_futures_daily(text, contracts)
            if parsed["publish_date"] != target.isoformat():
                raise ValueError(f"response date {parsed['publish_date']} != requested {target}")
        except (SourceError, urllib.error.URLError, OSError, ValueError, ET.ParseError) as exc:
            attempts.append({"date": target.isoformat(), "url": url, "status": "fail",
                             "error": str(exc)})
            continue
        attempts.append({"date": target.isoformat(), "url": url, "status": "ok"})
        return SourceResult(status="ok", source="cffex_daily", source_url=url,
                            fetched_at=fetched_at, fetched_at_local=local,
                            lookback_tried=attempts, raw_xml=text, **parsed)
    return SourceResult(status="fail", source="cffex_daily", publish_date=None,
                        rows=[], lookback_tried=attempts, fetched_at=fetched_at,
                        fetched_at_local=local, error="no usable daily XML in finite lookback")


# --------------------------------------------------------------------------- #
# 3. Chinamoney quotes + static terms
# --------------------------------------------------------------------------- #
def fetch_quotes(*, timeout: float = 45.0, retries: int = 3,
                 page_size: int = 20) -> SourceResult:
    """Fetch the interbank latest-trade snapshot WITH each bond's own showDate."""
    fetched_at, fetched_local = local_now()
    payload = {"flag": "1", "lang": "cn", "bondName": "",
               "pageNum": "1", "pageSize": str(page_size)}
    try:
        raw = _post(QUOTE_URL, payload,
                    "https://www.chinamoney.com.cn/chinese/zqjc/", timeout, retries)
    except SourceError as exc:
        return SourceResult(status=exc.kind, source="chinamoney_quotes",
                            fetched_at=fetched_at, fetched_at_local=fetched_local,
                            error=exc.detail, quotes={})

    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return SourceResult(status="shape", source="chinamoney_quotes",
                            fetched_at=fetched_at, fetched_at_local=fetched_local,
                            error=f"unparsable body: {exc}", quotes={})

    records = doc.get("records") or []
    if not records:
        return SourceResult(status="empty", source="chinamoney_quotes",
                            fetched_at=fetched_at, fetched_at_local=fetched_local,
                            error="no quote records", quotes={})

    quotes = {}
    for rec in records:
        code = (rec.get("bondcode") or "").strip()
        if not code:
            continue
        quotes[code] = {
            "defined_code": rec.get("code"),
            "bond_code": code,
            "short_name": rec.get("abdAssetEncdShrtDesc"),
            "clean_price": _num(rec.get("dmiLatestRate")),
            "ytm_pct": _num(rec.get("dmiLatestContraRate")),
            "weighted_ytm_pct": _num(rec.get("dmiWghtdContraRate")),
            "traded_amount_wan": _num(rec.get("dmiTtlTradedAmnt")),
            "term_to_maturity_text": rec.get("termToMaturity"),
            # The per-bond observation instant. This is what makes the snapshot
            # honestly mixed instead of pretending every bond was quoted together.
            "quote_time": rec.get("showDate"),
        }
    snapshot = (doc.get("data") or {})
    return SourceResult(status="ok", source="chinamoney_quotes",
                        publish_date=snapshot.get("showDateCN"),
                        quote_time=snapshot.get("showDateCN"),
                        quote_time_note=("data.showDateCN is the page-level snapshot "
                                         "label; each bond keeps its own showDate"),
                        fetched_at=fetched_at, fetched_at_local=fetched_local,
                        error=None, quotes=quotes, raw_json=doc,
                        record_count=len(quotes))


def fetch_bond_terms(defined_code: str, *, timeout: float = 25.0,
                     retries: int = 2) -> SourceResult:
    """Fetch one bond's static terms by its Chinamoney defined code."""
    fetched_at, fetched_local = local_now()
    if not defined_code:
        return SourceResult(status="empty", source="chinamoney_detail",
                            fetched_at=fetched_at, fetched_at_local=fetched_local,
                            error="no defined code for this bond", terms=None)
    try:
        raw = _post(DETAIL_URL, {"bondDefinedCode": defined_code},
                    "https://www.chinamoney.com.cn/chinese/zqjc/", timeout, retries)
    except SourceError as exc:
        return SourceResult(status=exc.kind, source="chinamoney_detail",
                            fetched_at=fetched_at, fetched_at_local=fetched_local,
                            error=exc.detail, terms=None)
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return SourceResult(status="shape", source="chinamoney_detail",
                            fetched_at=fetched_at, fetched_at_local=fetched_local,
                            error=f"unparsable body: {exc}", terms=None)

    info = (doc.get("data") or {}).get("bondBaseInfo") or {}
    if not info:
        return SourceResult(status="empty", source="chinamoney_detail",
                            fetched_at=fetched_at, fetched_at_local=fetched_local,
                            error="no bondBaseInfo in response", terms=None)
    terms = {
        "bond_full_name": _clean(info.get("bondFullName")),
        "bond_name": _clean(info.get("bondName")),
        "bond_code": _clean(info.get("bondCode")),
        "bond_type": _clean(info.get("bondType")),
        "issue_date": _clean(info.get("issueDate")),
        "maturity_date": _clean(info.get("mrtyDate")),
        "first_value_date": _clean(info.get("frstValueDate")),
        "coupon_type": _clean(info.get("couponType")),
        "coupon_frequency_text": _clean(info.get("couponFrqncy")),
        "coupon_rate_pct": _num(info.get("parCouponRate")),
        "bond_period_text": _clean(info.get("bondPeriod")),
        "issue_price": _num(info.get("issuePrice")),
        "par_value": _num(info.get("parValue")),
    }
    return SourceResult(status="ok", source="chinamoney_detail",
                        fetched_at=fetched_at, fetched_at_local=fetched_local,
                        error=None, terms=terms, raw_json=doc)


def write_quote_files(quote_result: SourceResult, terms_by_code: dict,
                      raw_dir, data_dir, stamp: str) -> dict:
    if not quote_result.ok:
        return {"written": False, "reason": f"status={quote_result['status']}"}
    raw_path = raw_dir / f"chinamoney_quotes_{stamp}.json"
    raw_path.write_text(json.dumps(quote_result["raw_json"], ensure_ascii=False),
                        encoding="utf-8")
    quote_csv = data_dir / f"chinamoney_quotes_{stamp}.csv"
    qcols = ["bond_code", "short_name", "clean_price", "ytm_pct", "weighted_ytm_pct",
             "traded_amount_wan", "term_to_maturity_text", "quote_time", "local_recorded_at"]
    with open(quote_csv, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=qcols, extrasaction="ignore")
        w.writeheader()
        for row in quote_result["quotes"].values():
            out = dict(row)
            out["local_recorded_at"] = quote_result["fetched_at"]
            w.writerow(out)

    terms_path = raw_dir / f"chinamoney_bond_terms_{stamp}.json"
    terms_path.write_text(json.dumps(terms_by_code, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    terms_csv = data_dir / f"chinamoney_bond_terms_{stamp}.csv"
    if terms_by_code:
        tcols = ["bond_code", "bond_name", "bond_type", "issue_date", "maturity_date",
                 "first_value_date", "coupon_type", "coupon_frequency_text",
                 "coupon_rate_pct", "bond_period_text", "status", "error"]
        with open(terms_csv, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=tcols, extrasaction="ignore")
            w.writeheader()
            for code, payload in terms_by_code.items():
                out = dict(payload.get("terms") or {})
                out["bond_code"] = code
                out["status"] = payload.get("status")
                out["error"] = payload.get("error")
                w.writerow(out)
    return {"written": True, "quotes_raw": str(raw_path), "quotes_csv": str(quote_csv),
            "terms_raw": str(terms_path), "terms_csv": str(terms_csv),
            "quote_rows": len(quote_result["quotes"]), "term_rows": len(terms_by_code)}


def _num(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "")
    if text in ("", "---", "-", "—"):
        return None
    try:
        import math
        number = float(text)
        return number if math.isfinite(number) else None
    except ValueError:
        return None


def _clean(value):
    if value is None:
        return None
    text = str(value).strip()
    return None if text in ("", "---", "-", "—") else text
