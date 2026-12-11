# -*- coding: utf-8 -*-
"""
EVO 平台执行记录器（skill-strategy-gate）

作用：在 EVO forge 平台真实入口执行放行协议时，自动生成标准化的「输入 → 输出」执行记录，
满足任务要求"必须从平台真实入口执行并留下输入与输出记录"。

用法：
  1. 本地验证：python run_record.py
  2. EVO forge：把 gate.py + datasource.py + run_record.py 贴进平台 Python 代码节点运行，
     或直接跑 `python run_record.py`，运行即留痕。

产出：生产产物/平台执行记录.json
  结构：{platform, skill, data_version, run_id, update_time, summary, records[]}
  records[] 每条 = {case_type, input(策略12字段), output(verdict + 逐条findings含证据)}
  即：输入了什么策略指标 → 每个检测器给了什么判定和证据 → 最终三态结论，全程可追溯。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import datasource as DS  # noqa: E402
import gate as G  # noqa: E402

DELIVERY_ROOT = Path(__file__).resolve().parents[2]
RECORD_PATH = DELIVERY_ROOT / "生产产物" / "平台执行记录.json"

DATA_VERSION = "strategy-gate-v2"


def build_record(platform: str = "EVO forge", update_time: str | None = None) -> dict:
    """对冻结案例集跑一遍门禁，产出标准化执行记录。"""
    cases = DS.load_cases()  # 20 条冻结案例（6 缺陷 + 4 边界缺陷 + 4 正常 + 6 修复）
    records = []
    for case_type, s in cases:
        s = dict(s)
        verdict, findings = G.gate(s)
        records.append({
            "case_type": case_type,
            "input": s,                        # 输入：策略回测指标（12 字段）
            "output": {
                "verdict": verdict,            # 输出：三态判定
                "findings": findings,          # 输出：逐检测器 status + evidence（回到原证据）
            },
        })

    def _cnt(t: str, v: str) -> int:
        return sum(1 for r, c in zip(records, cases) if c[0] == t and r["output"]["verdict"] == v)

    n_defect = sum(1 for c in cases if c[0] == "defect")
    n_edge = sum(1 for c in cases if c[0] == "edge")
    n_normal = sum(1 for c in cases if c[0] == "normal")
    n_fixed = sum(1 for c in cases if c[0] == "fixed")

    summary = {
        "n_cases": len(records),
        "检出率(召回)": f"{_cnt('defect', 'reject') + _cnt('edge', 'reject')}/{n_defect + n_edge}",
        "漏报(假阴性)": f"{n_edge - _cnt('edge', 'reject')}/{n_edge}",
        "误伤率(误报)": f"{n_normal - _cnt('normal', 'pass')}/{n_normal}",
        "修复复检闭环": f"{_cnt('fixed', 'pass')}/{n_fixed}",
    }

    return {
        "platform": platform,
        "skill": "strategy-gate",
        "data_version": DATA_VERSION,
        "run_id": "run-" + (update_time or datetime.now().strftime("%Y%m%d-%H%M%S")),
        "update_time": update_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": summary,
        "records": records,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="EVO 平台执行记录器")
    parser.add_argument("--platform", default="EVO forge", help="运行平台标识")
    parser.add_argument("--out", default=str(RECORD_PATH), help="记录输出路径")
    parser.add_argument("--no-write", action="store_true", help="只打印不落盘")
    args = parser.parse_args()

    doc = build_record(platform=args.platform)
    out = Path(args.out)
    if not args.no_write:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[platform-run] 已写入执行记录: {out}")
    print(f"[platform-run] platform={doc['platform']} run_id={doc['run_id']}")
    print(f"[platform-run] summary={json.dumps(doc['summary'], ensure_ascii=False)}")


if __name__ == "__main__":
    main()
