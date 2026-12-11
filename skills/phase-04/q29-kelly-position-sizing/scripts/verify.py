#!/usr/bin/env python3
"""
verify.py —— 干净环境自检

给接手的人用：不需要任何前置知识，跑这一条就知道能不能用、数学对不对、结果是否可复现。

    python3 verify.py                      # 环境 + 单元测试（不需要数据，约 25 秒）
    python3 verify.py --data /path/to/dir  # 额外用你的真实数据跑端到端（约 2 分钟）
    python3 verify.py --quick              # 只跑环境与最快的一组测试

本工具只接受真实数据。`--data` 指向的目录必须含
bars.csv / signals.csv / contract.json，且配置里填好 5 个来源与信号哈希。

退出码：0 全部通过 / 1 有失败项 / 2 环境不满足
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

REQUIRED = {
    "numpy": "1.24",
    "pandas": "2.0",
    "yaml": "6.0",
    "jsonschema": "4.0",
}
OPTIONAL = {"scipy": "1.10"}
PKG_NAME = {"yaml": "PyYAML"}

OK, BAD, WARN = "  ✓", "  ✗", "  !"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_python() -> bool:
    v = sys.version_info
    good = v >= (3, 10)
    print(f"{OK if good else BAD} Python {v.major}.{v.minor}.{v.micro}"
          f"{'' if good else ' （需要 >= 3.10，因为用了 X | None 语法）'}")
    return good


def check_deps() -> bool:
    import importlib
    from importlib.metadata import PackageNotFoundError, version

    all_good = True
    for mod, minver in REQUIRED.items():
        try:
            importlib.import_module(mod)
            try:
                v = version(PKG_NAME.get(mod, mod))
            except PackageNotFoundError:
                v = "?"
            print(f"{OK} {mod:12s} {v}")
        except ImportError:
            all_good = False
            print(f"{BAD} {mod:12s} 缺失 → pip install -r scripts/requirements.txt")

    for mod, minver in OPTIONAL.items():
        try:
            importlib.import_module(mod)
            print(f"{OK} {mod:12s} {version(mod)}  (可选)")
        except (ImportError, PackageNotFoundError):
            print(f"{WARN} {mod:12s} 未安装 — 2 项独立求解器交叉验证会跳过")

    if not all_good:
        print("\n  先执行:  pip install -r scripts/requirements.txt")
    return all_good


def run_suite(name: str) -> bool:
    path = SCRIPTS / "tests" / name
    r = subprocess.run([sys.executable, str(path)], capture_output=True, text=True)
    last = [l for l in r.stdout.strip().splitlines() if "passed" in l]
    summary = last[-1] if last else "(无输出)"
    good = r.returncode == 0
    print(f"{OK if good else BAD} {name:22s} {summary.strip()}")
    if not good:
        print(r.stdout[-2000:])
        print(r.stderr[-2000:])
    return good


def check_data_config(data_dir: str | None) -> Path | None:
    """为 --data 生成一份临时 real 配置（数据来源需由用户自己填）。"""
    if not data_dir:
        return None
    d = Path(data_dir).resolve()
    if not (d / "signals.csv").exists():
        print(f"{BAD} --data 目录缺少 signals.csv: {d}")
        return None
    import hashlib
    print(f"{OK} 数据目录             {d}")
    h = hashlib.sha256((d / "signals.csv").read_bytes()).hexdigest()
    print(f"  信号 sha256          {h[:32]}…")
    print(f"  提示：把该哈希填入配置的 strategy.signal_file_sha256")
    return d


def run_pipeline(cfg: Path) -> tuple[bool, str | None]:
    r = subprocess.run([sys.executable, str(SCRIPTS / "run.py"),
                        "--config", str(cfg), "--freeze-baseline"],
                       capture_output=True, text=True, cwd=SCRIPTS)
    good = r.returncode == 0
    print(f"{OK if good else BAD} 端到端管线           退出码 {r.returncode}")
    if not good:
        print(r.stdout[-3000:])
        print(r.stderr[-3000:])
        return False, None
    import yaml
    outdir = ROOT / yaml.safe_load(cfg.read_text(encoding="utf-8"))["outputs"]["directory"]
    m = outdir / "metrics.csv"
    return True, sha256(m) if m.exists() else None


def check_reproducible(cfg: Path, first_hash: str | None) -> bool:
    result = subprocess.run([sys.executable, str(SCRIPTS / "run.py"), "--config", str(cfg)],
                   capture_output=True, text=True, cwd=SCRIPTS)
    import yaml
    outdir = ROOT / yaml.safe_load(cfg.read_text(encoding="utf-8"))["outputs"]["directory"]
    m = outdir / "metrics.csv"
    second = sha256(m) if m.exists() else None
    good = result.returncode == 0 and first_hash is not None and first_hash == second
    print(f"{OK if good else BAD} 逐位可复现           "
          f"{(first_hash or '')[:16]}… {'一致' if good else '不一致'}")
    return good


def check_artifacts(cfg: Path) -> bool:
    import yaml
    need = ["research_protocol.md", "data_audit.md", "model_spec.md", "config.yaml",
            "trades.csv", "equity_curve.csv", "metrics.csv", "delta_curve.csv",
            "robustness_report.md", "conclusion.md", "io_index.json", "training_manifest.json",
            "params_snapshot.json", "events.csv", "ledger_reconciliation.json",
            "matching_calibration.csv", "matching_audit.csv", "cost_stress.csv",
            "baseline_lock.json", "comparison_lock.json"]
    d = ROOT / yaml.safe_load(cfg.read_text(encoding="utf-8"))["outputs"]["directory"]
    missing = [f for f in need if not (d / f).exists()]
    good = not missing
    print(f"{OK if good else BAD} 产物完整性           "
          f"{len(need) - len(missing)}/{len(need)}{'' if good else ' 缺: ' + str(missing)}")
    return good


def check_fail_closed() -> bool:
    """坏配置必须被拒，且不能抛未捕获异常。"""
    import yaml
    tmp = Path(tempfile.mkdtemp())
    try:
        cfg = yaml.safe_load((ROOT / "assets" / "config.research.yaml").read_text(encoding="utf-8"))
        cfg["research"]["mode"] = "real"
        cfg["outputs"]["directory"] = str(tmp / "outputs")
        cfg["model_params"]["ruin_cap"]["x_stress"] = 0.1      # 故意非法
        bad = tmp / "bad.yaml"
        bad.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        r = subprocess.run([sys.executable, str(SCRIPTS / "run.py"),
                            "--config", str(bad), "--root", str(ROOT)],
                           capture_output=True, text=True)
        good = r.returncode == 2
        print(f"{OK if good else BAD} 坏配置被拒            退出码 {r.returncode}"
              f"（期望 2）")
        return good
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="只跑环境与最快测试")
    ap.add_argument("--data", default=None,
                    help="用你的真实数据目录跑端到端（含 bars/signals/contract）")
    ap.add_argument("--config", default=None, help="配合 --data 使用的配置路径")
    a = ap.parse_args()

    print("=" * 62)
    print(" kelly-position-sizing 自检")
    print(f" 根目录: {ROOT}")
    print("=" * 62)

    print("\n[1/5] 环境")
    ok_env = check_python() and check_deps()
    if not ok_env:
        print("\n环境不满足，停止。")
        return 2

    print("\n[2/5] 单元测试")
    ok_tests = all([run_suite("test_math.py"),
                    run_suite("test_properties.py"),
                    run_suite("test_pipeline.py")])

    if a.quick:
        print("\n[3/4] 已跳过（--quick）")
        print("\n" + "=" * 62)
        print(" 结果:", "PASS" if ok_tests else "FAIL")
        print("=" * 62)
        return 0 if ok_tests else 1

    print("\n[3/4] 数据与端到端")
    dpath = check_data_config(a.data)
    ok_pipe = ok_repro = ok_art = not (a.data or a.config) or bool(dpath is not None and a.config)
    if dpath is not None and a.config:
        ok_pipe, h = run_pipeline(Path(a.config).resolve())
        if ok_pipe:
            print("\n[4/4] 可复现性与产物")
            ok_repro = check_reproducible(Path(a.config).resolve(), h)
            ok_art = check_artifacts(Path(a.config).resolve())
    else:
        print(f"{OK} 端到端              跳过（未提供 --data/--config）")
        print(f"{OK} 可复现性            跳过")
        print(f"{OK} 产物完整性          跳过")

    print("\n[4/4] 失败边界")
    ok_fc = check_fail_closed()

    allok = ok_tests and ok_pipe and ok_repro and ok_art and ok_fc
    print("\n" + "=" * 62)
    print(" 结果:", "PASS ✓ 已执行的检查通过" if allok else "FAIL ✗ 见上方失败项")
    print("=" * 62)
    if allok:
        print("""
 说明：以上通过仅覆盖实际执行的检查。未提供真实数据时没有验证研究结果。
      本工具不接受合成数据。跑真实研究请填 assets/config.research.yaml，
      然后用 --data/--config 指定你的数据；缺任一来源或哈希即拒跑。""")
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main())
