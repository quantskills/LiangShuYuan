# -*- coding: utf-8 -*-
"""公司公告利好利空打分 —— 公告数据源（读取公告数据文件 / 内置样例）。

数据现实（真机实测，勿凭清单臆断）：
- 东财公告列表接口 `np-anotice-stock.eastmoney.com/api/security/ann` 直连可用（沙箱无外网时不可用）；
- 正文接口 `np-cnotice-stock.eastmoney.com/api/content/ann?art_code=...` 的 `notice_content` 字段即公告全文；
- 本 skill 规则版打分只依赖标题，正文供 LLM 版（离线跑，结果见公告LLM打分表_20260919.csv）。

公告数据文件格式（UTF-8，`|` 分隔）：
  日期|代码|名称|公告标题
"""

from __future__ import annotations

import csv
import io
import os
from typing import Optional

# 内置样例（规则引擎演示用，无需联网）
DEMO_ANNOUNCEMENTS = [
    ("20260919", "600825", "新华传媒", "关于筹划发行股份购买资产暨关联交易事项停牌的公告"),
    ("20260919", "301309", "万得凯", "关于终止发行股份及支付现金购买资产并募集配套资金事项的公告"),
    ("20260919", "603230", "内蒙新华", "内蒙古新华发行集团股份有限公司股票交易风险提示公告"),
    ("20260919", "603162", "海通发展", "关于首次公开发行部分限售股上市流通的公告"),
    ("20260919", "605198", "安德利", "关于收购宁波甬强科技有限公司控制权暨签署股权转让协议的公告"),
    ("20260919", "601825", "沪农商行", "关于2026年绿色金融债券(第一期)发行完毕的公告"),
    ("20260919", "688025", "杰普特", "关于向特定对象发行A股股票摊薄即期回报与填补措施的公告"),
]


def load_announcements(path: Optional[str] = None) -> list[tuple]:
    """
    读取公告数据文件，返回 [(date, code, name, title), ...]。

    Args:
        path: 公告数据文件路径（`日期|代码|名称|公告标题`，`|` 分隔）。
              若为 None，返回内置样例。

    Returns:
        list[tuple]: (date, code, name, title) 四元组列表。
    """
    if path is None:
        return [t for t in DEMO_ANNOUNCEMENTS]

    if not os.path.exists(path):
        raise FileNotFoundError(f"公告数据文件不存在: {path}")

    rows = []
    with io.open(path, encoding="utf-8-sig") as f:
        for i, line in enumerate(f):
            line = line.rstrip("\n").strip()
            if not line:
                continue
            parts = line.split("|")
            if i == 0 and "日期" in parts[0]:  # 表头
                continue
            if len(parts) < 4:
                continue
            date, code, name, title = parts[0], parts[1], parts[2], parts[3]
            rows.append((date, code, name, title))
    if not rows:
        raise ValueError(f"公告数据文件无有效记录: {path}")
    return rows


def load_llm_scores(path: str) -> list[dict]:
    """
    读取 LLM 版打分 CSV（表头：代码,名称,公告标题,分数,方向,打分理由），
    返回已打分的记录列表 [{date, code, name, title, score, direction, reason}, ...]。
    这是生产产物的最终口径（DeepSeek-V4-pro 逐条读正文打分），与 `公告LLM打分表_20260919.csv` 一致。
    """
    if not os.path.exists(path):
        raise FileNotFoundError(f"LLM 打分 CSV 不存在: {path}")

    rows = list(csv.reader(io.open(path, encoding="utf-8-sig")))
    data = rows[1:] if rows else []
    out = []
    for r in data:
        if len(r) < 6:
            continue
        code, name, title = r[0].strip(), r[1].strip(), r[2].strip()
        try:
            score = int(r[3])
        except (ValueError, IndexError):
            score = 0
        direction = r[4].strip()
        reason = r[5].strip() if len(r) > 5 else ""
        out.append({
            "date": "", "code": code, "name": name, "title": title,
            "score": score, "direction": direction, "reason": reason,
        })
    if not out:
        raise ValueError(f"LLM 打分 CSV 无有效记录: {path}")
    return out


def fetch_eastmoney_announcements(page_size: int = 100, max_pages: int = 8) -> list[tuple]:
    """
    从东财公告接口实时抓取公告列表（需外网；沙箱无外网时抛异常）。

    返回 [(date, code, name, title), ...]，仅保留命中的资本运作类公告。
    """
    import json
    import time
    import urllib.request

    KEYWORDS = ["并购", "收购", "购买", "发行", "重组", "增发", "定增", "募集",
                "要约", "借壳", "股权转让", "重大资产", "非公开发行", "吸收合并"]

    def _fetch(page):
        url = (
            "https://np-anotice-stock.eastmoney.com/api/security/ann"
            f"?sr=-1&page_size={page_size}&page_index={page}"
            "&ann_type=A&client_source=web&f_node=0&s_node=0"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        return json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore"))

    rows, seen = [], set()
    for page in range(1, max_pages + 1):
        try:
            data = _fetch(page)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"东财公告接口拉取失败（可能沙箱无外网）: {exc}") from exc
        lst = (data.get("data") or {}).get("list") or []
        if not lst:
            break
        for it in lst:
            title = (it.get("title_ch") or it.get("title") or "").strip()
            date = (it.get("notice_date") or "")[:10]
            codes = it.get("codes") or []
            if not codes:
                continue
            code = codes[0].get("stock_code", "")
            name = codes[0].get("short_name", "")
            if code and any(k in title for k in KEYWORDS) and (code, title) not in seen:
                seen.add((code, title))
                rows.append((date, code, name, title))
        time.sleep(0.3)
    return rows
