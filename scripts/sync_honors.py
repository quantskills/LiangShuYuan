#!/usr/bin/env python3
"""Sync public honors leaderboard from https://lsy.quant789.com/api/v1/honors into data/honors.json and README.md."""
from __future__ import annotations

import json
import pathlib
import re
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "honors.json"
SITE_DATA_FILE = ROOT / "site" / "data" / "honors.json"
README_FILE = ROOT / "README.md"

ENDPOINTS = {
    "overall": "https://lsy.quant789.com/api/v1/honors",
    "LEGACY-2026-01": "https://lsy.quant789.com/api/v1/honors?cohortId=legacy-members-2026-1",
    "LEGACY-2026-02": "https://lsy.quant789.com/api/v1/honors?cohortId=legacy-members-2026-2",
    "LSY-03": "https://lsy.quant789.com/api/v1/honors?cohortId=cohort_lsy03_production",
    "LSY-04": "https://lsy.quant789.com/api/v1/honors?cohortId=cohort_lsy04_production",
}

COHORT_TITLES = [
    ("LEGACY-2026-01", "量枢院一期（2026年5月）"),
    ("LEGACY-2026-02", "量枢院二期（2026年7月）"),
    ("LSY-03", "量枢院三期（2026年8月）"),
    ("LSY-04", "量枢院四期（2026年11月）"),
]


def esc(text: str | None) -> str:
    if not text:
        return "—"
    return str(text).replace("|", "\\|").replace("\r", "").replace("\n", " ").strip()


def medal(rank: int) -> str:
    return {1: "🥇 1", 2: "🥈 2", 3: "🥉 3"}.get(rank, str(rank))


def render_honors_markdown(honors: dict) -> str:
    overall = honors["overall"]
    gen_at = overall.get("generatedAt", "")[:10]
    ranking = overall.get("ranking", [])
    total_points = sum(r.get("points", 0) for r in ranking)
    total_results = sum(r.get("scoredResultCount", 0) for r in ranking)

    lines: list[str] = []
    lines.append(
        f"> 实时数据源：[https://lsy.quant789.com/honors](https://lsy.quant789.com/honors) · "
        f"快照日期：`{gen_at}` · 已授权公开上榜成员 **{len(ranking)}** 位 · "
        f"累计公开积分 **{total_points}** 分 · 累计计分成果 **{total_results}** 项。"
    )
    lines.append(
        "> 仅展示在量枢院平台授权公开荣誉的在院成员，严格遵循平台脱敏与隐私规范；运行 `python scripts/sync_honors.py` 可随时刷新。"
    )
    lines.append("")
    lines.append("### 累计积分总榜")
    lines.append("")
    lines.append("| 排名 | 成员昵称 | 编号 | 成就等级 | 累计积分 | 计分成果数 |")
    lines.append("|:---:|---|---|:---:|---:|---:|")
    for r in ranking:
        ach = (r.get("achievement") or {}).get("name") or "—"
        lines.append(
            f"| {medal(r['rank'])} | **{esc(r['nickname'])}** | `{esc(r['memberNumber'])}` | "
            f"{esc(ach)} | **{r['points']}** | {r['scoredResultCount']} |"
        )
    lines.append("")
    lines.append("### 分期荣誉榜（1～4 期）")
    lines.append("")
    for code, label in COHORT_TITLES:
        c_data = honors.get(code) or {}
        c_rank = c_data.get("ranking", [])
        c_scored = [r for r in c_rank if r.get("points", 0) > 0]
        lines.append(f"<details>")
        lines.append(
            f"<summary><strong>{label}</strong> — 公开上榜 {len(c_rank)} 人（当期有积分 {len(c_scored)} 人）</summary>"
        )
        lines.append("")
        lines.append("| 期次排名 | 成员昵称 | 编号 | 当期积分 | 当期计分成果 |")
        lines.append("|:---:|---|---|---:|---:|")
        for r in c_rank:
            lines.append(
                f"| {medal(r['rank'])} | {esc(r['nickname'])} | `{esc(r['memberNumber'])}` | "
                f"**{r['points']}** | {r['scoredResultCount']} |"
            )
        lines.append("")
        lines.append("</details>")
        lines.append("")
    return "\n".join(lines).rstrip()


def fetch_honors() -> dict:
    out = {}
    for key, url in ENDPOINTS.items():
        req = urllib.request.Request(url, headers={"User-Agent": "LiangShuYuan-Honors-Sync/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))["data"]
        # Strip personal bio fields before persisting or displaying
        for r in data.get("ranking", []):
            r.pop("bio", None)
        out[key] = data
    return out


def update_readme(honors: dict) -> None:
    readme = README_FILE.read_text(encoding="utf-8")
    gen_dot = honors["overall"].get("generatedAt", "")[:10].replace("-", ".")
    if gen_dot:
        readme = re.sub(
            r"数据快照-\d{4}\.\d{2}\.\d{2}-6366f1",
            f"数据快照-{gen_dot}-6366f1",
            readme,
        )
    block = f"<!-- HONORS:START -->\n{render_honors_markdown(honors)}\n<!-- HONORS:END -->"
    updated, count = re.subn(
        r"<!-- HONORS:START -->.*?<!-- HONORS:END -->",
        block,
        readme,
        flags=re.S,
    )
    if count != 1:
        raise RuntimeError("Could not find unique HONORS markers in README.md")
    README_FILE.write_text(updated, encoding="utf-8")


def main() -> None:
    honors = fetch_honors()
    serialized = json.dumps(honors, ensure_ascii=False, indent=2) + "\n"
    DATA_FILE.write_text(serialized, encoding="utf-8")
    if SITE_DATA_FILE.parent.exists():
        SITE_DATA_FILE.write_text(serialized, encoding="utf-8")
    update_readme(honors)
    print(f"Synced honors successfully: overall={len(honors['overall']['ranking'])} members.")


if __name__ == "__main__":
    main()
