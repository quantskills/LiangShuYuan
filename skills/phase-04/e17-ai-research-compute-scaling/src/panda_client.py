#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PandaData 零依赖真实取数客户端（标准库实现，复刻官方SDK的HTTP协议）。

- 登录: POST https://pandadata.pandaaiquant.com/pandaData/dataUser/login
        payload={username, password:md5}, 返回 data=JWT
- 取数: POST https://pandadata.pandaaiquant.com/pandaData/multi/getStockDaily
        header Authorization=<JWT> (无Bearer前缀), payload={"symbols":[...],"startDate","endDate"}
- token 仅内存，密码从环境变量 PANDA_PWD 读取，绝不落盘。
"""
import gzip
import hashlib
import json
import os
import urllib.request

ROOT_URL = "https://pandadata.pandaaiquant.com"
_LOGIN = ROOT_URL + "/pandaData/dataUser/login"
_MULTI = ROOT_URL + "/pandaData/multi/"

_TOKEN = None


def _post(url, payload, token=None, gzip_body=False):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if gzip_body:
        body = gzip.compress(body)
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": "panda_data/1.0.7"}
    if gzip_body:
        headers["Content-Encoding"] = "gzip"
    if token:
        headers["Authorization"] = token
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    r = urllib.request.urlopen(req, timeout=40)
    raw = r.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    # 服务端日线/财报返回 Parquet（PAR1 魔数），用 pyarrow 解成 Python 记录
    if raw[:4] == b"PAR1":
        import io
        import pyarrow.parquet as pq
        table = pq.read_table(io.BytesIO(raw))
        return {"code": "200", "data": table.to_pylist(), "format": "parquet"}
    return json.loads(raw.decode("utf-8", "ignore"))


def login(username=None, password=None):
    global _TOKEN
    username = username or os.environ.get("PANDA_USER") or os.environ.get("PANDA_DATA_USERNAME")
    password = password or os.environ.get("PANDA_PWD") or os.environ.get("PANDA_DATA_PASSWORD")
    if not username or not password:
        raise RuntimeError("缺少凭据：请设环境变量 PANDA_USER（或 PANDA_DATA_USERNAME）与 PANDA_PWD（或 PANDA_DATA_PASSWORD）")
    d = _post(_LOGIN, {"username": username, "password": hashlib.md5(password.encode()).hexdigest()})
    if str(d.get("code")) == "200" and d.get("data"):  # code 返回字符串 '200'
        _TOKEN = d["data"]
        return d  # 不打印token
    raise RuntimeError(f"登录失败: code={d.get('code')} msg={d.get('message')}")


def call(endpoint, payload):
    if not _TOKEN:
        login()
    return _post(_MULTI + endpoint.lstrip("/"), payload, token=_TOKEN, gzip_body=False)


def get_stock_daily(symbols, start, end, fields=None):
    p = {"symbols": symbols if isinstance(symbols, list) else [symbols],
         "startDate": start, "endDate": end}
    if fields:
        p["fields"] = fields
    return call("getStockDaily", p)


def get_index_daily(symbols, start, end, fields=None):
    p = {"symbol": symbols if isinstance(symbols, list) else [symbols],
         "startDate": start, "endDate": end}
    if fields:
        p["fields"] = fields
    return call("getIndexDaily", p)


if __name__ == "__main__":
    login()
    print("[LOGIN] OK (token in memory only)")
    d = get_stock_daily(["000651.SZ"], "20240101", "20240110")
    print("[DAILY] keys:", list(d.keys()))
    # 只展示结构，不假设字段名
    data = d.get("data")
    print("[DAILY] data type:", type(data).__name__)
    if isinstance(data, dict):
        print("[DAILY] data keys:", list(data.keys())[:15])
    elif isinstance(data, list):
        print("[DAILY] rows:", len(data), "sample:", str(data[0])[:300] if data else "empty")
