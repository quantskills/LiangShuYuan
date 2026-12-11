from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


HARD_TOKENS = (
    "invalid_iopv",
    "missing_component_price",
    "iopv_not_self_calculated",
    "iopv_reconciliation_failed",
    "cash_component_overlap_unconfirmed",
    "cash_substitution_ratio_gt_5pct",
    "creation_or_redemption_disabled",
)


def _default_output_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "etf-premium-scan-output"


def _append_reason(text: object, reason: str, enabled: bool) -> str:
    parts = []
    if pd.notna(text) and str(text):
        parts = [part for part in str(text).split(";") if part]
    if enabled and reason not in parts:
        parts.append(reason)
    if not enabled:
        parts = [part for part in parts if part != reason]
    return ";".join(parts)


def harden_scan_frame(
    scan: pd.DataFrame,
    iopv_reconciliation_threshold: float = 0.05,
    block_unconfirmed_cash_component_overlap: bool = True,
) -> pd.DataFrame:
    df = scan.copy()
    if "premium_history_source" not in df.columns:
        df["premium_history_source"] = "preexisting_scan_output"

    df["cash_component_overlap_amount"] = df.get("cash_component_overlap_amount", 0.0)
    df["adjusted_cash_component"] = df.get("adjusted_cash_component", df["cash_component"])
    df["cash_component_overlap_risk"] = (
        (pd.to_numeric(df["cash_substitution_amount"], errors="coerce").fillna(0) > 0)
        & (pd.to_numeric(df["cash_component"], errors="coerce").fillna(0).abs() > 1e-9)
        & (pd.to_numeric(df["cash_component_overlap_amount"], errors="coerce").fillna(0) == 0)
    )
    df["cash_component_overlap_blocked"] = (
        df["cash_component_overlap_risk"]
        & block_unconfirmed_cash_component_overlap
    )

    df["cr_implied_iopv"] = float("nan")
    cr_mask = (
        (pd.to_numeric(df["creation_unit_value"], errors="coerce") > 0)
        & (pd.to_numeric(df["creation_unit"], errors="coerce") > 0)
    )
    df.loc[cr_mask, "cr_implied_iopv"] = (
        pd.to_numeric(df.loc[cr_mask, "creation_unit_value"], errors="coerce")
        / pd.to_numeric(df.loc[cr_mask, "creation_unit"], errors="coerce")
    )
    df["iopv_rel_diff"] = float("nan")
    compare_mask = (
        df["self_calc_possible"].fillna(False).astype(bool)
        & df["cr_implied_iopv"].notna()
        & (df["cr_implied_iopv"] > 0)
        & (pd.to_numeric(df["iopv"], errors="coerce") > 0)
    )
    df.loc[compare_mask, "iopv_rel_diff"] = (
        pd.to_numeric(df.loc[compare_mask, "iopv"], errors="coerce")
        / df.loc[compare_mask, "cr_implied_iopv"]
        - 1
    ).abs()
    df["iopv_reconciliation_status"] = "no_reference"
    df.loc[~df["self_calc_possible"].fillna(False).astype(bool), "iopv_reconciliation_status"] = "not_self_calculated"
    df.loc[
        compare_mask & (df["iopv_rel_diff"] <= iopv_reconciliation_threshold),
        "iopv_reconciliation_status",
    ] = "pass"
    df.loc[
        compare_mask & (df["iopv_rel_diff"] > iopv_reconciliation_threshold),
        "iopv_reconciliation_status",
    ] = "failed"

    failed_reconciliation = df["iopv_reconciliation_status"].eq("failed")
    overlap_blocked = df["cash_component_overlap_blocked"].fillna(False).astype(bool)
    df["block_reason"] = df.apply(
        lambda row: _append_reason(row["block_reason"], "iopv_reconciliation_failed", bool(failed_reconciliation.loc[row.name])),
        axis=1,
    )
    df["block_reason"] = df.apply(
        lambda row: _append_reason(row["block_reason"], "cash_component_overlap_unconfirmed", bool(overlap_blocked.loc[row.name])),
        axis=1,
    )

    df["arbitrage_gate_pass"] = df["block_reason"].fillna("").astype(str).eq("")
    hard_mask = df["block_reason"].fillna("").astype(str).map(
        lambda text: any(token in text.split(";") for token in HARD_TOKENS)
    )
    df["signal"] = "watch"
    df.loc[df["arbitrage_gate_pass"], "signal"] = "arbitrage"
    df.loc[hard_mask, "signal"] = "blocked"

    df["tradable"] = (
        df.get("direction_allowed", pd.Series(True, index=df.index)).fillna(True).astype(bool)
        & df["missing_price_count"].fillna(0).eq(0)
        & df["self_calc_possible"].fillna(False).astype(bool)
        & ~failed_reconciliation
        & ~overlap_blocked
        & (pd.to_numeric(df["cash_substitution_ratio"], errors="coerce") <= 0.05)
        & (pd.to_numeric(df["iopv"], errors="coerce") > 0)
    )
    df.loc[df["signal"].eq("blocked"), "risk_level"] = "high"
    if "data_quality_score" in df.columns:
        df["data_quality_score"] = (
            100
            - (pd.to_numeric(df["missing_price_count"], errors="coerce").fillna(0).clip(upper=2) * 30)
            - (failed_reconciliation.astype(int) * 30)
            - (overlap_blocked.astype(int) * 20)
            - (pd.to_numeric(df["cash_substitution_ratio"], errors="coerce").fillna(0).clip(upper=0.2) * 100)
            - (pd.to_numeric(df["suspend_weight"], errors="coerce").fillna(0).clip(upper=1.0) * 20)
        ).clip(lower=0).round(2)
    if "premium_lookback_days" in df.columns:
        cols = [col for col in df.columns if col != "premium_history_source"]
        cols.insert(cols.index("premium_lookback_days") + 1, "premium_history_source")
        df = df[cols]
    return df


def harden_parquet(path: Path, threshold: float, block_cash_overlap: bool) -> tuple[int, int, int]:
    scan = pd.read_parquet(path)
    before = int((scan["signal"] == "arbitrage").sum()) if "signal" in scan.columns else 0
    hardened = harden_scan_frame(scan, threshold, block_cash_overlap)
    after = int((hardened["signal"] == "arbitrage").sum())
    blocked = int((hardened["signal"] == "blocked").sum())
    hardened.to_parquet(path, index=False)
    return before, after, blocked


def main() -> None:
    parser = argparse.ArgumentParser(description="为已落地 ETF scan parquet 追加 IOPV/现金项硬防护")
    parser.add_argument("--output-dir", default=None, help="结果目录；默认 ETF/etf-premium-scan-output")
    parser.add_argument("--threshold", type=float, default=0.05, help="IOPV reconciliation 相对偏离阈值")
    parser.add_argument(
        "--allow-unconfirmed-cash-overlap",
        action="store_true",
        help="只标记现金项重叠风险，不阻断信号",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir).resolve() if args.output_dir else _default_output_dir()
    paths = [output_dir / "etf_premium_scan.parquet"]
    parts_dir = output_dir / "parts"
    if parts_dir.exists():
        paths.extend(sorted(parts_dir.glob("scan_*.parquet")))

    for path in paths:
        if not path.exists():
            raise FileNotFoundError(path)
        before, after, blocked = harden_parquet(
            path,
            args.threshold,
            block_cash_overlap=not args.allow_unconfirmed_cash_overlap,
        )
        print(f"{path}: arbitrage {before} -> {after}, blocked={blocked}")


if __name__ == "__main__":
    main()
