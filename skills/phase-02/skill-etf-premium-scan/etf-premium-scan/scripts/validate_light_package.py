from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd


REQUIRED_COLUMNS = {
    "trade_date",
    "asset_type",
    "fund_code",
    "fund_name",
    "iopv",
    "iopv_source",
    "self_calc_possible",
    "cr_implied_iopv",
    "iopv_rel_diff",
    "iopv_reconciliation_status",
    "cash_component",
    "adjusted_cash_component",
    "cash_component_overlap_risk",
    "cash_component_overlap_blocked",
    "premium_bp",
    "premium_zscore",
    "premium_lookback_days",
    "premium_history_source",
    "z_threshold_used",
    "net_edge_bp",
    "cash_substitution_ratio",
    "tradable",
    "direction",
    "arbitrage_gate_pass",
    "signal",
    "risk_level",
    "block_reason",
    "data_quality_score",
    "data_version",
    "update_time",
}

ALLOWED_SIGNALS = {"arbitrage", "watch", "blocked"}
ALLOWED_RECONCILIATION = {"pass", "failed", "no_reference", "not_self_calculated"}


def _bool_series(series: pd.Series) -> pd.Series:
    if series.dtype == bool:
        return series.fillna(False)
    text = series.fillna(False).astype(str).str.strip().str.lower()
    return text.isin({"true", "1", "yes", "y"})


def _contains_reason(series: pd.Series, reason: str) -> pd.Series:
    return series.fillna("").astype(str).str.split(";").map(lambda parts: reason in parts)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def validate_light_package(package_root: Path) -> dict[str, object]:
    failures: list[str] = []
    package_root = package_root.resolve()
    production_skill = package_root / "SKILL.md"
    development_skill = package_root / "etf-premium-scan" / "SKILL.md"
    output_readme = package_root / "etf-premium-scan-output" / "README.md"
    scan_path = package_root / "etf-premium-scan-output" / "etf_premium_scan.parquet"

    for path in (production_skill, development_skill, output_readme, scan_path):
        if not path.exists():
            failures.append(f"缺少文件: {path}")

    if failures:
        raise AssertionError("\n".join(failures))

    docs = {
        "production_skill": _read_text(production_skill),
        "development_skill": _read_text(development_skill),
        "output_readme": _read_text(output_readme),
    }
    for name, text in docs.items():
        if ".claude/skills" in text:
            failures.append(f"{name} 仍包含旧入口 .claude/skills")
        if re.search(r"[A-Za-z]:\\", text):
            failures.append(f"{name} 仍包含 Windows 绝对路径")
    if "etf-premium-scan-output/etf_premium_scan.parquet" not in docs["production_skill"]:
        failures.append("production_skill 未声明相对路径的主结果样本")

    scan = pd.read_parquet(scan_path)
    if scan.empty:
        failures.append("主结果样本为空")

    missing_columns = sorted(REQUIRED_COLUMNS - set(scan.columns))
    if missing_columns:
        failures.append(f"主结果缺少字段: {missing_columns}")

    if failures:
        raise AssertionError("\n".join(failures))

    duplicate_keys = int(scan[["trade_date", "fund_code"]].duplicated().sum())
    if duplicate_keys:
        failures.append(f"主结果存在重复 (trade_date, fund_code): {duplicate_keys}")

    invalid_signals = sorted(set(scan["signal"].dropna().astype(str)) - ALLOWED_SIGNALS)
    if invalid_signals:
        failures.append(f"signal 存在非法取值: {invalid_signals}")

    invalid_reconciliation = sorted(
        set(scan["iopv_reconciliation_status"].dropna().astype(str)) - ALLOWED_RECONCILIATION
    )
    if invalid_reconciliation:
        failures.append(f"iopv_reconciliation_status 存在非法取值: {invalid_reconciliation}")

    zscore = pd.to_numeric(scan["premium_zscore"], errors="coerce")
    if not zscore.notna().any():
        failures.append("premium_zscore 全为空")

    failed_reconciliation = scan["iopv_reconciliation_status"].eq("failed")
    if failed_reconciliation.any():
        failed_rows = scan.loc[failed_reconciliation]
        if not failed_rows["signal"].eq("blocked").all():
            failures.append("IOPV 复核失败的行未全部 blocked")
        if not _contains_reason(failed_rows["block_reason"], "iopv_reconciliation_failed").all():
            failures.append("IOPV 复核失败的行缺少 iopv_reconciliation_failed 阻断原因")
        if _bool_series(failed_rows["tradable"]).any():
            failures.append("IOPV 复核失败的行仍被标记为 tradable")

    cash_overlap_blocked = _bool_series(scan["cash_component_overlap_blocked"])
    if cash_overlap_blocked.any():
        overlap_rows = scan.loc[cash_overlap_blocked]
        if not overlap_rows["signal"].eq("blocked").all():
            failures.append("现金项重叠阻断行未全部 blocked")
        if not _contains_reason(overlap_rows["block_reason"], "cash_component_overlap_unconfirmed").all():
            failures.append("现金项重叠阻断行缺少 cash_component_overlap_unconfirmed 阻断原因")
        if _bool_series(overlap_rows["tradable"]).any():
            failures.append("现金项重叠阻断行仍被标记为 tradable")

    arbitrage = scan["signal"].eq("arbitrage")
    if arbitrage.any():
        arb = scan.loc[arbitrage]
        arb_z = pd.to_numeric(arb["premium_zscore"], errors="coerce")
        arb_threshold = pd.to_numeric(arb["z_threshold_used"], errors="coerce")
        if arb["block_reason"].fillna("").astype(str).ne("").any():
            failures.append("arbitrage 行仍带有 block_reason")
        if arb_z.isna().any():
            failures.append("arbitrage 行存在空 premium_zscore")
        if (arb_z.abs() < arb_threshold).any():
            failures.append("arbitrage 行未全部通过 z-score 阈值")
        if arb["iopv_reconciliation_status"].eq("failed").any():
            failures.append("arbitrage 行包含 IOPV 复核失败")
        if _bool_series(arb["cash_component_overlap_blocked"]).any():
            failures.append("arbitrage 行包含现金项重叠阻断")
        if not _bool_series(arb["self_calc_possible"]).all():
            failures.append("arbitrage 行未全部满足 self_calc_possible")
        if not arb["iopv_source"].eq("self_calculated_basket").all():
            failures.append("arbitrage 行未全部使用 self_calculated_basket")

    tradable = _bool_series(scan["tradable"])
    if tradable.any():
        tradable_rows = scan.loc[tradable]
        if not tradable_rows["iopv_reconciliation_status"].ne("failed").all():
            failures.append("tradable 行包含 IOPV 复核失败")
        if _bool_series(tradable_rows["cash_component_overlap_blocked"]).any():
            failures.append("tradable 行包含现金项重叠阻断")
        if (pd.to_numeric(tradable_rows["cash_substitution_ratio"], errors="coerce") > 0.05).any():
            failures.append("tradable 行现金替代比例超过 5%")
        if (pd.to_numeric(tradable_rows["iopv"], errors="coerce") <= 0).any():
            failures.append("tradable 行存在无效 IOPV")

    if failures:
        raise AssertionError("\n".join(failures))

    return {
        "path": str(scan_path),
        "rows": int(len(scan)),
        "columns": int(len(scan.columns)),
        "date_min": str(scan["trade_date"].min()),
        "date_max": str(scan["trade_date"].max()),
        "date_count": int(scan["trade_date"].nunique()),
        "signals": scan["signal"].value_counts(dropna=False).to_dict(),
        "reconciliation": scan["iopv_reconciliation_status"].value_counts(dropna=False).to_dict(),
        "zscore_nonnull": int(zscore.notna().sum()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="验证 ETF 轻量交付包的路径、字段和信号硬防护")
    parser.add_argument(
        "--package-root",
        default=None,
        help="ETF 轻量包根目录；默认使用本脚本上两级目录",
    )
    args = parser.parse_args()

    package_root = Path(args.package_root).resolve() if args.package_root else Path(__file__).resolve().parents[2]
    summary = validate_light_package(package_root)
    print("ETF 轻量交付包验证通过")
    for key, value in summary.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
