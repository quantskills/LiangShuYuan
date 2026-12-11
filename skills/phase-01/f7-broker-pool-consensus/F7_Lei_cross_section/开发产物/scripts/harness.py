import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd


REQUIRED_PRODUCTION_COLUMNS = [
    "trade_date",
    "asset_type",
    "symbol",
    "underlying",
    "exchange",
    "factor_id",
    "factor_name",
    "factor_value",
    "consensus_ratio",
    "consensus_direction",
    "active_core_brokers",
    "bullish_core_brokers",
    "bearish_core_brokers",
    "core_broker_list",
    "score",
    "rank",
    "signal",
    "consensus_threshold",
    "core_brokers",
    "data_version",
    "update_time",
]

OPTIONAL_PRODUCTION_COLUMNS = [
    "underlying",
    "exchange",
    "rank",
    "confidence",
]


def repo_root_from_script():
    return Path(__file__).resolve().parents[2]


def add_result(results, name, passed, detail="", data=None):
    results.append(
        {
            "name": name,
            "passed": bool(passed),
            "detail": detail,
            "data": data or {},
        }
    )


def read_parquet(path):
    try:
        return pd.read_parquet(path), None
    except Exception as exc:
        return None, str(exc)


def run_command(cmd, cwd):
    completed = subprocess.run(
        cmd,
        cwd=cwd,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    return completed.returncode, completed.stdout


def check_structure(root, results):
    expected_paths = [
        root / "开发产物" / "SKILL.md",
        root / "开发产物" / "references" / "data_guide.md",
        root / "开发产物" / "scripts" / "factor.py",
        root / "开发产物" / "scripts" / "validate.py",
        root / "开发产物" / "scripts" / "backtest.py",
        root / "开发产物" / "scripts" / "harness.py",
        root / "开发产物" / "main_factor_panel.csv",
        root / "生产产物" / "SKILL.md",
        root / "生产产物" / "数据库.parquet",
    ]
    missing = [str(path.relative_to(root)) for path in expected_paths if not path.exists()]
    add_result(
        results,
        "交付目录结构检查",
        not missing,
        "全部必需文件存在" if not missing else "缺失文件: " + ", ".join(missing),
        {"missing": missing},
    )


def check_production_data(root, results):
    parquet_path = root / "生产产物" / "数据库.parquet"
    df, error = read_parquet(parquet_path)
    if error:
        add_result(results, "生产 Parquet 可读取检查", False, error)
        return None

    add_result(
        results,
        "生产 Parquet 可读取检查",
        True,
        f"读取成功，行数 {len(df)}，字段数 {len(df.columns)}",
        {"rows": len(df), "columns": list(df.columns)},
    )

    missing_cols = [col for col in REQUIRED_PRODUCTION_COLUMNS if col not in df.columns]
    add_result(
        results,
        "生产字段完整性检查",
        not missing_cols,
        "必需字段完整" if not missing_cols else "缺失字段: " + ", ".join(missing_cols),
        {"missing_columns": missing_cols, "optional_present": [c for c in OPTIONAL_PRODUCTION_COLUMNS if c in df.columns]},
    )

    if missing_cols:
        return df

    key_cols = ["trade_date", "symbol", "factor_id"]
    duplicate_count = int(df.duplicated(key_cols).sum())
    add_result(
        results,
        "生产主键唯一检查",
        duplicate_count == 0,
        f"重复主键数: {duplicate_count}",
        {"key_columns": key_cols, "duplicate_count": duplicate_count},
    )

    null_counts = df[REQUIRED_PRODUCTION_COLUMNS].isna().sum()
    null_total = int(null_counts.sum())
    add_result(
        results,
        "生产必需字段非空检查",
        null_total == 0,
        f"必需字段空值总数: {null_total}",
        {"null_counts": {k: int(v) for k, v in null_counts.items()}},
    )

    score_numeric = pd.to_numeric(df["score"], errors="coerce")
    score_bad = int((score_numeric.isna() | (score_numeric < 0) | (score_numeric > 100)).sum())
    add_result(
        results,
        "score 范围检查",
        score_bad == 0,
        f"score 越界或非数值数量: {score_bad}",
        {"min": float(score_numeric.min()), "max": float(score_numeric.max()), "bad_count": score_bad},
    )

    allowed_signals = {-1, 0, 1, "buy", "sell", "hold", "BUY", "SELL", "HOLD"}
    bad_signal_count = int((~df["signal"].isin(allowed_signals)).sum())
    add_result(
        results,
        "signal 合法性检查",
        bad_signal_count == 0,
        f"非法 signal 数量: {bad_signal_count}",
        {"signals": sorted([str(x) for x in df["signal"].dropna().unique().tolist()])},
    )

    factor_ids = sorted(df["factor_id"].dropna().astype(str).unique().tolist())
    add_result(
        results,
        "factor_id 检查",
        factor_ids == ["F7"],
        f"factor_id: {factor_ids}",
        {"factor_ids": factor_ids},
    )

    return df


def check_futures_roll_rules(root, results):
    parquet_path = root / "生产产物" / "数据库.parquet"
    map_path = root / "开发产物" / "dominant_contract_map.csv"
    if not parquet_path.exists() or not map_path.exists():
        add_result(results, "期货移仓换月口径检查", False, "缺少生产 Parquet 或 dominant_contract_map.csv")
        return

    factor_df, error = read_parquet(parquet_path)
    if error:
        add_result(results, "期货移仓换月口径检查", False, error)
        return

    try:
        map_df = pd.read_csv(map_path)
    except Exception as exc:
        add_result(results, "期货移仓换月口径检查", False, str(exc))
        return

    required_map_cols = ["underlying", "date", "dominant_contract", "exchange"]
    missing_map_cols = [col for col in required_map_cols if col not in map_df.columns]
    if missing_map_cols:
        add_result(results, "期货移仓换月口径检查", False, "主力合约映射缺失字段: " + ", ".join(missing_map_cols))
        return

    factor_df = factor_df.copy()
    map_df = map_df.copy()
    factor_df["trade_date"] = factor_df["trade_date"].astype(str)
    factor_df["underlying"] = factor_df["underlying"].astype(str)
    factor_df["symbol"] = factor_df["symbol"].astype(str)
    map_df["date"] = map_df["date"].astype(str)
    map_df["underlying"] = map_df["underlying"].astype(str)
    map_df["dominant_contract"] = map_df["dominant_contract"].astype(str)

    duplicate_map = int(map_df.duplicated(["underlying", "date"]).sum())
    merged = factor_df.merge(
        map_df,
        left_on=["underlying", "trade_date"],
        right_on=["underlying", "date"],
        how="left",
        suffixes=("", "_map"),
    )
    missing_map = int(merged["dominant_contract"].isna().sum())
    symbol_mismatch = int((merged["symbol"].astype(str) != merged["dominant_contract"].astype(str)).sum())
    passed = duplicate_map == 0 and missing_map == 0 and symbol_mismatch == 0
    add_result(
        results,
        "期货移仓换月口径检查",
        passed,
        (
            f"映射重复数: {duplicate_map}; 未匹配映射数: {missing_map}; "
            f"symbol 与 dominant_contract 不一致数: {symbol_mismatch}"
        ),
        {
            "duplicate_map": duplicate_map,
            "missing_map": missing_map,
            "symbol_mismatch": symbol_mismatch,
        },
    )


def check_development_panel(root, results):
    panel_path = root / "开发产物" / "main_factor_panel.csv"
    try:
        df = pd.read_csv(panel_path)
    except Exception as exc:
        add_result(results, "开发面板可读取检查", False, str(exc))
        return None

    required_cols = ["date", "underlying", "factor_value", "score", "signal", "ret_1d", "ret_5d", "ret_10d"]
    missing_cols = [col for col in required_cols if col not in df.columns]
    add_result(
        results,
        "开发面板字段检查",
        not missing_cols,
        "开发面板字段完整" if not missing_cols else "缺失字段: " + ", ".join(missing_cols),
        {"rows": len(df), "missing_columns": missing_cols},
    )

    if not missing_cols:
        duplicate_count = int(df.duplicated(["date", "underlying", "factor_id"]).sum())
        factor_missing = int(df["factor_value"].isna().sum())
        add_result(
            results,
            "开发面板数据质量检查",
            duplicate_count == 0 and factor_missing == 0,
            f"重复主键数: {duplicate_count}; 因子缺失数: {factor_missing}",
            {"duplicate_count": duplicate_count, "factor_missing": factor_missing},
        )
    return df


def run_validation_and_backtest(root, results, run_scripts):
    if not run_scripts:
        add_result(results, "验证/回测脚本执行", True, "已跳过脚本执行，仅做静态数据检查")
        return

    scripts_dir = root / "开发产物" / "scripts"
    panel_file = root / "开发产物" / "main_factor_panel.csv"
    commands = [
        ("validate.py", [sys.executable, str(scripts_dir / "validate.py"), "--panel-file", str(panel_file)]),
        ("backtest.py", [sys.executable, str(scripts_dir / "backtest.py"), "--panel-file", str(panel_file)]),
    ]
    logs = {}
    all_passed = True
    for name, cmd in commands:
        code, output = run_command(cmd, root)
        logs[name] = {"returncode": code, "output_tail": output[-4000:]}
        if code != 0:
            all_passed = False
    add_result(
        results,
        "验证/回测脚本执行",
        all_passed,
        "validate.py 和 backtest.py 均执行成功" if all_passed else "至少一个脚本执行失败",
        logs,
    )


def write_reports(root, results):
    passed_count = sum(1 for item in results if item["passed"])
    failed = [item for item in results if not item["passed"]]
    status = "PASS" if not failed else "FAIL"
    report = {
        "factor_id": "F7",
        "factor_name": "Main Position Consensus Factor",
        "status": status,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed_count": passed_count,
        "failed_count": len(failed),
        "results": results,
    }

    json_path = root / "harness_report.json"
    md_path = root / "harness_report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# F7 Harness 验收报告",
        "",
        f"- 状态：{status}",
        f"- 生成时间：{report['generated_at']}",
        f"- 通过项：{passed_count}",
        f"- 失败项：{len(failed)}",
        "",
        "## 检查结果",
        "",
        "| 检查项 | 状态 | 说明 |",
        "|---|---|---|",
    ]
    for item in results:
        lines.append(f"| {item['name']} | {'PASS' if item['passed'] else 'FAIL'} | {item['detail']} |")
    if failed:
        lines.extend(["", "## 失败项", ""])
        for item in failed:
            lines.append(f"- {item['name']}：{item['detail']}")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report, md_path, json_path


def run_harness(root, run_scripts=True):
    results = []
    check_structure(root, results)
    check_production_data(root, results)
    check_futures_roll_rules(root, results)
    check_development_panel(root, results)
    run_validation_and_backtest(root, results, run_scripts)
    return write_reports(root, results)


def parse_args():
    parser = argparse.ArgumentParser(description="Run F7 alpha delivery harness.")
    parser.add_argument(
        "--root",
        default=None,
        help="F7 root directory. Defaults to two levels above this script.",
    )
    parser.add_argument(
        "--skip-scripts",
        action="store_true",
        help="Skip validate.py and backtest.py execution.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    root_dir = Path(args.root).resolve() if args.root else repo_root_from_script()
    report_data, md_report, json_report = run_harness(root_dir, run_scripts=not args.skip_scripts)
    print(f"status: {report_data['status']}")
    print(f"markdown_report: {md_report}")
    print(f"json_report: {json_report}")
    sys.exit(0 if report_data["status"] == "PASS" else 1)
