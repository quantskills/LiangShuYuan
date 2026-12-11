#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EVO 工作站一键分析入口。

如果能在 EVO 云端工作站运行代码（而非纯网页对话）：
  1. 把本项目上传到 EVO 工作区
  2. 将真实输出 JSONL 放到 runs/evo_<id>/<TASK>_<BUDGET>.jsonl
  3. python evo_workspace/run.py --run-id <id>
脚本会：冻结校验 → v1曲线 → v2停止判定 → 生成报告。全部 token_mode=proxy。
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd):
    print(f"\n$ {' '.join(cmd)}")
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        print(f"[ABORT] 命令失败：{cmd}"); sys.exit(r.returncode)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True, help="runs 下的目录名，如 evo_20261118")
    args = ap.parse_args()
    evo_dir = f"runs/{args.run_id}"
    if not (ROOT / evo_dir).exists():
        print(f"[ABORT] 找不到 {evo_dir}，请先放入真实输出JSONL"); sys.exit(1)

    run([sys.executable, "scripts/hash_freeze.py", "check"])
    run([sys.executable, "src/pipeline_v1.py", "--mode", "evo", "--evo-dir", evo_dir,
         "--out", f"runs/{args.run_id}_v1"])
    run([sys.executable, "src/pipeline_v2.py", "--mode", "evo", "--evo-dir", evo_dir,
         "--out", f"runs/{args.run_id}_v2"])
    run([sys.executable, "src/report.py", "--result", f"runs/{args.run_id}_v2/result.json",
         "--out", f"reports/report_{args.run_id}.md"])
    print(f"\n[EVO RUN COMPLETE] 报告：reports/report_{args.run_id}.md")


if __name__ == "__main__":
    main()
