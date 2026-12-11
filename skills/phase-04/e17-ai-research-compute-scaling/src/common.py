#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用工具：路径、canonical json、耗时计时。"""
import json
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cfg_path(rel: str) -> Path:
    return ROOT / rel


def load_json(rel: str):
    return json.loads(cfg_path(rel).read_text(encoding="utf-8"))


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@contextmanager
def timer():
    t0 = time.perf_counter()
    yield lambda: round(time.perf_counter() - t0, 4)
