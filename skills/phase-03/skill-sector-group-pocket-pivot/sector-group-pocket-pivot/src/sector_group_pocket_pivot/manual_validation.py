"""Deterministic sampling and agreement calculations for human review."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import pandas as pd


class AgreementStatus(str, Enum):
    NOT_RUN = "NOT_RUN"
    INCOMPLETE = "INCOMPLETE"
    PASS = "PASS"
    FAIL = "FAIL"


@dataclass(frozen=True)
class AgreementResult:
    compared: int
    agreements: int
    agreement_rate: float | None
    status: AgreementStatus
    threshold: float = 0.95


def load_sample_spec(path: Path) -> dict[str, Any]:
    """Load and validate a deterministic sample specification."""
    spec = json.loads(path.read_text(encoding="utf-8"))
    required = ("trading_days", "stocks_per_day", "industry_date_combinations")
    missing = [key for key in required if key not in spec]
    if missing:
        raise ValueError("sample specification missing: " + ", ".join(missing))
    if int(spec["trading_days"]) < 20 or int(spec["stocks_per_day"]) < 20:
        raise ValueError("sample specification must cover 20 trading days and 20 stocks per day")
    if int(spec["industry_date_combinations"]) < 30:
        raise ValueError("sample specification must cover 30 industry-date combinations")
    return spec


def _require_columns(frame: pd.DataFrame, columns: tuple[str, ...]) -> None:
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError("sample data missing: " + ", ".join(missing))


def _truthy(values: pd.Series) -> pd.Series:
    """Interpret boolean CSV values without treating the string FALSE as true."""
    if pd.api.types.is_bool_dtype(values):
        return values.fillna(False)
    return values.fillna("").astype(str).str.strip().str.lower().isin({"1", "true", "yes", "y"})


def sample_stock_days(
    candidates: pd.DataFrame,
    *,
    days: int = 20,
    stocks_per_day: int = 20,
    seed: int = 18,
) -> pd.DataFrame:
    """Select a reproducible stock-day sample with complete daily coverage."""
    _require_columns(candidates, ("analysis_date", "symbol"))
    if days < 1 or stocks_per_day < 1:
        raise ValueError("days and stocks_per_day must be positive")
    frame = candidates.copy()
    frame["analysis_date"] = frame["analysis_date"].astype(str)
    frame["symbol"] = frame["symbol"].astype(str)
    frame = frame.drop_duplicates(["analysis_date", "symbol"])
    counts = frame.groupby("analysis_date", sort=True)["symbol"].nunique()
    eligible_dates = counts[counts >= stocks_per_day].index.tolist()
    if len(eligible_dates) < days:
        raise ValueError(
            f"sample requires {days} trading days with {stocks_per_day} stocks per day"
        )
    chosen_dates = (
        pd.Series(eligible_dates).sample(n=days, random_state=seed).sort_values().tolist()
    )
    rows: list[pd.DataFrame] = []
    for date in chosen_dates:
        daily = frame.loc[frame["analysis_date"].eq(date)].sort_values("symbol")
        rows.append(
            daily.sample(n=stocks_per_day, random_state=seed + len(rows)).sort_values("symbol")
        )
    return (
        pd.concat(rows, ignore_index=True)
        .sort_values(["analysis_date", "symbol"])
        .reset_index(drop=True)
    )


def sample_industry_dates(
    candidates: pd.DataFrame,
    *,
    minimum: int = 30,
    seed: int = 18,
) -> pd.DataFrame:
    """Select a reproducible sample of distinct industry-date combinations."""
    _require_columns(candidates, ("analysis_date", "industry_code"))
    if minimum < 1:
        raise ValueError("minimum must be positive")
    combinations = candidates[["analysis_date", "industry_code"]].copy()
    combinations["analysis_date"] = combinations["analysis_date"].astype(str)
    combinations["industry_code"] = combinations["industry_code"].astype(str)
    combinations = combinations.drop_duplicates().sort_values(["analysis_date", "industry_code"])
    if len(combinations) < minimum:
        raise ValueError(f"sample requires {minimum} industry-date combinations")
    return (
        combinations.sample(n=minimum, random_state=seed)
        .sort_values(["analysis_date", "industry_code"])
        .reset_index(drop=True)
    )


def calculate_status(
    agreement_rate: float | None,
    *,
    reviewed_count: int,
    minimum_reviewed: int,
    threshold: float = 0.95,
) -> AgreementStatus:
    """Classify review status, requiring the complete minimum sample first."""
    if minimum_reviewed < 1:
        raise ValueError("minimum_reviewed must be positive")
    if reviewed_count < minimum_reviewed or agreement_rate is None:
        return AgreementStatus.INCOMPLETE
    if not 0 <= agreement_rate <= 1:
        raise ValueError("agreement_rate must be between zero and one")
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be between zero and one")
    return AgreementStatus.PASS if agreement_rate >= threshold else AgreementStatus.FAIL


def calculate_agreement(
    reviewed: pd.DataFrame,
    *,
    reviewed_column: str = "reviewed",
    matches_column: str = "matches",
    minimum_reviewed: int,
    threshold: float = 0.95,
) -> AgreementResult:
    """Calculate agreement from reviewed rows and their matches only."""
    _require_columns(reviewed, (reviewed_column, matches_column))
    reviewed_mask = _truthy(reviewed[reviewed_column])
    comparable = reviewed.loc[reviewed_mask, matches_column]
    compared = len(comparable)
    agreements = int(_truthy(comparable).sum())
    rate = agreements / compared if compared else None
    return AgreementResult(
        compared=compared,
        agreements=agreements,
        agreement_rate=rate,
        status=calculate_status(
            rate,
            reviewed_count=compared,
            minimum_reviewed=minimum_reviewed,
            threshold=threshold,
        ),
        threshold=threshold,
    )


def build_fixture_candidates(spec: dict[str, Any]) -> pd.DataFrame:
    """Expand the small JSON fixture spec into candidate stock-day rows."""
    dates = pd.bdate_range(spec.get("start_date", "2026-01-05"), periods=int(spec["trading_days"]))
    stocks = int(spec["stocks_per_day"])
    industries = max(3, int(spec.get("industries", 3)))
    return pd.DataFrame(
        [
            {
                "analysis_date": date.strftime("%Y%m%d"),
                "symbol": f"MV{stock:03d}",
                "industry_code": f"I{stock % industries:02d}",
                "reference_label": "no_signal",
                "manual_label": "",
            }
            for date in dates
            for stock in range(stocks)
        ]
    )
