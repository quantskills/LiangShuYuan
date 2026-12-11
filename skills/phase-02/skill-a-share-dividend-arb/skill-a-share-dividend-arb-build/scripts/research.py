"""Costless calendar-time aggregation for overlapping dividend events.

This module intentionally does *not* simulate a self-financing trading account.
It constructs a factor-style research index by reconstituting all active event
windows at every trading-day open with equal event weights capped at 5%.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Iterable, Mapping

import numpy as np
import pandas as pd

from core import CostConfig, DividendArbError, calculate_event_return, normalize_date


class ResearchAggregationError(DividendArbError):
    """Raised when the research aggregation cannot be audited exactly."""


@dataclass(frozen=True)
class ResearchAggregationConfig:
    """Frozen descriptive-aggregation parameters."""

    max_event_weight: float = 0.05

    def validate(self) -> None:
        value = float(self.max_event_weight)
        if not math.isfinite(value) or not math.isclose(
            value, 0.05, rel_tol=0.0, abs_tol=1e-12
        ):
            raise ResearchAggregationError(
                "max_event_weight is frozen at 0.05 by methodology; "
                f"got {value!r}"
            )


@dataclass
class ResearchAggregationResult:
    daily: pd.DataFrame
    constituents: pd.DataFrame
    diagnostics: dict[str, Any]
    config: dict[str, Any]


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _date(value: Any) -> str | None:
    return normalize_date(value)


def _truth(value: Any) -> bool:
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def selected_research_events(
    events: pd.DataFrame,
    *,
    mode: str,
    selected_only: bool = True,
    min_yield: float | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Select event observations without imposing any portfolio capacity rule."""

    if mode not in {"pre", "post"}:
        raise ResearchAggregationError(f"unknown mode: {mode}")
    frame = events.copy()
    frame = frame.loc[frame[f"{mode}_eligible"].map(_truth)]
    if selected_only:
        frame = frame.loc[frame[f"{mode}_default_rule"].map(_truth)]
    if min_yield is not None:
        field = (
            "pre_estimated_net_yield"
            if mode == "pre"
            else "post_estimated_gross_yield"
        )
        frame = frame.loc[
            pd.to_numeric(frame[field], errors="coerce").ge(float(min_yield))
        ]
    if start_date is not None:
        frame = frame.loc[frame["ex_date"].astype(str).ge(str(start_date))]
    if end_date is not None:
        frame = frame.loc[frame["ex_date"].astype(str).le(str(end_date))]
    return frame.copy()


def _event_schedule(
    event: Mapping[str, Any],
    *,
    mode: str,
    holding_days: int,
    costs: CostConfig,
    open_dividend_tax_rate: float,
) -> dict[str, Any] | None:
    """Build an auditable open-price wealth path for one observable event."""

    entry_date = _date(event.get(f"{mode}_entry_date"))
    entry_price = _number(event.get(f"{mode}_entry_open"))
    data_as_of = _date(event.get("data_as_of"))
    if data_as_of is None or entry_date is None:
        raise ResearchAggregationError(
            f"selected event has invalid entry/data date: {event.get('event_id')}"
        )
    if entry_date > data_as_of:
        return None
    if entry_price is None or entry_price <= 0:
        raise ResearchAggregationError(
            f"selected observable event has invalid entry open: "
            f"{event.get('event_id')}"
        )

    requested_suffix = f"d{int(holding_days):02d}"
    requested_exit_date = _date(event.get(f"path_date_{requested_suffix}"))
    terminal = calculate_event_return(
        event,
        mode=mode,
        holding_days=holding_days,
        costs=costs,
    )
    d20_date = _date(event.get("path_date_d20"))
    if terminal is None:
        if d20_date is None:
            raise ResearchAggregationError(
                "selected pending event has no D20 trading-calendar boundary: "
                f"{event.get('event_id')}"
            )
        if d20_date <= data_as_of:
            raise ResearchAggregationError(
                f"selected event has no realizable exit through D20: "
                f"{event.get('event_id')}"
            )

    exit_date = _date(terminal.get("exit_date")) if terminal is not None else None
    exit_price = _number(terminal.get("exit_price")) if terminal is not None else None
    marks: dict[str, float] = {entry_date: float(entry_price)}
    for offset in range(21):
        suffix = f"d{offset:02d}"
        mark_date = _date(event.get(f"path_date_{suffix}"))
        mark_price = _number(event.get(f"path_open_{suffix}"))
        if (
            mark_date is None
            or mark_date < entry_date
            or mark_date > data_as_of
            or (exit_date is not None and mark_date > exit_date)
        ):
            continue
        if mark_price is not None and mark_price > 0:
            marks[mark_date] = float(mark_price)
    if exit_date is not None:
        if exit_price is None or exit_price <= 0:
            raise ResearchAggregationError(
                f"completed event has invalid exit price: {event.get('event_id')}"
            )
        marks[exit_date] = float(exit_price)

    gross_cash = (
        float(_number(event.get("gross_cash_per_share")) or 0.0)
        if mode == "pre"
        else 0.0
    )
    if terminal is not None:
        tax_cash = (
            float(_number(terminal.get("after_tax_cash_per_share")) or 0.0)
            if mode == "pre"
            else 0.0
        )
    else:
        tax_cash = (
            gross_cash * (1 - float(open_dividend_tax_rate))
            if mode == "pre"
            else 0.0
        )
    ex_date = _date(event.get("ex_date"))
    return {
        "event_id": str(event.get("event_id")),
        "ts_code": str(event.get("ts_code")),
        "name": event.get("stock_name"),
        "mode": mode,
        "entry_date": entry_date,
        "exit_date": exit_date,
        "requested_exit_date": requested_exit_date,
        "data_as_of": data_as_of,
        "ex_date": ex_date,
        "gross_cash_per_share": gross_cash,
        "tax_adjusted_cash_per_share": tax_cash,
        "tax_adjustment_provisional": terminal is None and mode == "pre",
        "marks": marks,
        "status": "completed" if exit_date is not None else "pending",
    }


def _mark_at(schedule: Mapping[str, Any], date: str) -> float:
    marks = schedule["marks"]
    exact = _number(marks.get(date))
    if exact is not None and exact > 0:
        return float(exact)
    raise ResearchAggregationError(
        "selected active event lacks an exact raw-open mark on "
        f"{date}: {schedule.get('event_id')}; forward filling is forbidden"
    )


def _price_at(schedule: Mapping[str, Any], date: str) -> float:
    return _mark_at(schedule, date)


def _wealth_per_share(
    schedule: Mapping[str, Any],
    date: str,
    *,
    cash_field: str,
) -> float:
    price = _price_at(schedule, date)
    ex_date = schedule.get("ex_date")
    cash = (
        float(schedule.get(cash_field) or 0.0)
        if ex_date is not None and date >= str(ex_date)
        else 0.0
    )
    wealth = price + cash
    if not math.isfinite(wealth) or wealth <= 0:
        raise ResearchAggregationError(
            f"invalid event wealth on {date}: {schedule.get('event_id')}"
        )
    return wealth


def _longest_zero_run(values: Iterable[int], dates: list[str]) -> dict[str, Any]:
    best = (0, None, None)
    current = 0
    start: str | None = None
    for value, date in zip(values, dates):
        if int(value) == 0:
            if current == 0:
                start = date
            current += 1
            if current > best[0]:
                best = (current, start, date)
        else:
            current = 0
            start = None
    return {
        "trading_intervals": int(best[0]),
        "start_date": best[1],
        "end_date": best[2],
    }


def aggregate_calendar_time_research(
    events: pd.DataFrame,
    *,
    calendar_dates: Iterable[str],
    mode: str,
    holding_days: int,
    costs: CostConfig | None = None,
    config: ResearchAggregationConfig | None = None,
    event_start_date: str | None = None,
    event_end_date: str | None = None,
    selected_only: bool = True,
    min_yield: float | None = None,
) -> ResearchAggregationResult:
    """Build a costless daily-reconstituted event research index.

    The weight at interval start ``t`` is ``min(0.05, 1 / N_t)``
    for every active event.  This is a descriptive aggregation, not holdings,
    trades, or a self-financing portfolio simulation.
    """

    costs = costs or CostConfig()
    config = config or ResearchAggregationConfig()
    config.validate()
    if mode not in {"pre", "post"}:
        raise ResearchAggregationError(f"unknown mode: {mode}")
    if holding_days < (0 if mode == "pre" else 1) or holding_days > 20:
        raise ResearchAggregationError(
            f"{mode} holding_days must be "
            f"{'0' if mode == 'pre' else '1'}..20"
        )
    candidates = selected_research_events(
        events,
        mode=mode,
        selected_only=selected_only,
        min_yield=min_yield,
        start_date=event_start_date,
        end_date=event_end_date,
    )
    open_dividend_tax_rate = (
        costs.dividend_tax_override
        if costs.dividend_tax_override is not None
        else costs.dividend_tax_short
    )
    schedules: list[dict[str, Any]] = []
    for event in candidates.to_dict("records"):
        schedule = _event_schedule(
            event,
            mode=mode,
            holding_days=holding_days,
            costs=costs,
            open_dividend_tax_rate=float(open_dividend_tax_rate),
        )
        if schedule is not None:
            schedules.append(schedule)

    calendar = sorted(
        {
            normalize_date(value, allow_none=False)
            for value in calendar_dates
            if value is not None
        }
    )
    if len(calendar) < 2:
        raise ResearchAggregationError(
            "calendar-time research aggregation requires at least two trading days"
        )
    data_as_of_values = [
        str(schedule["data_as_of"]) for schedule in schedules if schedule.get("data_as_of")
    ]
    if data_as_of_values:
        latest = max(data_as_of_values)
        calendar = [date for date in calendar if date <= latest]
    if len(calendar) < 2:
        raise ResearchAggregationError(
            "calendar has fewer than two observable trading days"
        )

    daily_rows: list[dict[str, Any]] = []
    constituent_rows: list[dict[str, Any]] = []
    gross_index = 1.0
    tax_index = 1.0
    duplicate_stock_intervals = 0
    for start_date, end_date in zip(calendar[:-1], calendar[1:]):
        active = [
            schedule
            for schedule in schedules
            if str(schedule["entry_date"]) <= start_date
            and (
                schedule.get("exit_date") is None
                or start_date < str(schedule["exit_date"])
            )
            and end_date <= str(schedule["data_as_of"])
        ]
        active = sorted(
            active,
            key=lambda item: (
                str(item.get("ts_code")),
                str(item.get("event_id")),
            ),
        )
        count = len(active)
        event_weight = (
            min(float(config.max_event_weight), 1.0 / count) if count else 0.0
        )
        invested_fraction = count * event_weight
        gross_return = 0.0
        tax_return = 0.0
        stock_counts: dict[str, int] = {}
        for schedule in active:
            gross_start = _wealth_per_share(
                schedule,
                start_date,
                cash_field="gross_cash_per_share",
            )
            gross_end = _wealth_per_share(
                schedule,
                end_date,
                cash_field="gross_cash_per_share",
            )
            tax_start = _wealth_per_share(
                schedule,
                start_date,
                cash_field="tax_adjusted_cash_per_share",
            )
            tax_end = _wealth_per_share(
                schedule,
                end_date,
                cash_field="tax_adjusted_cash_per_share",
            )
            event_gross = gross_end / gross_start - 1
            event_tax = tax_end / tax_start - 1
            start_open = _mark_at(schedule, start_date)
            next_open = _mark_at(schedule, end_date)
            ex_date = schedule.get("ex_date")
            cash_enters_interval = (
                ex_date is not None
                and start_date < str(ex_date) <= end_date
            )
            gross_contribution = event_weight * event_gross
            tax_contribution = event_weight * event_tax
            gross_return += gross_contribution
            tax_return += tax_contribution
            symbol = str(schedule["ts_code"])
            stock_counts[symbol] = stock_counts.get(symbol, 0) + 1
            constituent_rows.append(
                {
                    "date": start_date,
                    "next_date": end_date,
                    "mode": mode,
                    "event_id": schedule["event_id"],
                    "ts_code": symbol,
                    "name": schedule.get("name"),
                    "entry_date": schedule["entry_date"],
                    "exit_date": schedule.get("exit_date"),
                    "status": schedule["status"],
                    "tax_adjustment_provisional": bool(
                        schedule["tax_adjustment_provisional"]
                    ),
                    "start_open": start_open,
                    "next_open": next_open,
                    "gross_cash_per_share_applied": (
                        float(schedule["gross_cash_per_share"])
                        if cash_enters_interval
                        else 0.0
                    ),
                    "after_tax_cash_per_share_applied": (
                        float(schedule["tax_adjusted_cash_per_share"])
                        if cash_enters_interval
                        else 0.0
                    ),
                    "event_weight": event_weight,
                    "gross_event_return": event_gross,
                    "tax_adjusted_before_trading_cost_event_return": event_tax,
                    "gross_contribution": gross_contribution,
                    "tax_adjusted_before_trading_cost_contribution": tax_contribution,
                }
            )
        duplicate_stock_intervals += sum(
            max(value - 1, 0) for value in stock_counts.values()
        )
        if invested_fraction > 1 + 1e-12:
            raise ResearchAggregationError(
                f"research exposure exceeds 100% on {start_date}"
            )
        gross_index *= 1 + gross_return
        tax_index *= 1 + tax_return
        daily_rows.append(
            {
                "date": start_date,
                "next_date": end_date,
                "mode": mode,
                "active_event_count": count,
                "event_weight": event_weight,
                "invested_fraction": invested_fraction,
                "cash_fraction": 1 - invested_fraction,
                "gross_return": gross_return,
                "tax_adjusted_before_trading_cost_return": tax_return,
                "gross_index": gross_index,
                "tax_adjusted_before_trading_cost_index": tax_index,
                "entries_at_interval_start": int(
                    sum(schedule["entry_date"] == start_date for schedule in schedules)
                ),
                "exits_at_interval_end": int(
                    sum(schedule.get("exit_date") == end_date for schedule in schedules)
                ),
            }
        )

    daily = pd.DataFrame(daily_rows)
    constituents = pd.DataFrame(constituent_rows)
    active_values = pd.to_numeric(daily["active_event_count"], errors="raise")
    invested_values = pd.to_numeric(daily["invested_fraction"], errors="raise")
    diagnostics = {
        "analysis_type": "calendar_time_research_aggregation",
        "is_simulated_trading_strategy": False,
        "is_self_financing_portfolio_backtest": False,
        "daily_reconstitution_assumed": True,
        "transaction_costs_modeled": False,
        "rebalancing_costs_modeled": False,
        "all_active_events_participate": True,
        "hard_slots": False,
        "capacity_skipped_event_count": 0,
        "same_stock_events_kept_independent": True,
        "selected_event_count": int(len(candidates)),
        "observable_event_count": int(len(schedules)),
        "completed_event_count": int(
            sum(schedule["status"] == "completed" for schedule in schedules)
        ),
        "open_event_count": int(
            sum(schedule["status"] != "completed" for schedule in schedules)
        ),
        "provisional_tax_event_count": int(
            sum(
                bool(schedule["tax_adjustment_provisional"])
                for schedule in schedules
            )
        ),
        "open_mark_forward_fill_used": False,
        "calendar_intervals": int(len(daily)),
        "active_intervals": int(active_values.gt(0).sum()),
        "zero_active_intervals": int(active_values.eq(0).sum()),
        "longest_zero_active_run": _longest_zero_run(
            active_values.astype(int).tolist(),
            daily["date"].astype(str).tolist(),
        ),
        "average_active_events_all_intervals": float(active_values.mean()),
        "average_active_events_when_active": (
            float(active_values.loc[active_values.gt(0)].mean())
            if active_values.gt(0).any()
            else 0.0
        ),
        "maximum_active_events": int(active_values.max()),
        "average_invested_fraction": float(invested_values.mean()),
        "maximum_invested_fraction": float(invested_values.max()),
        "fully_invested_intervals": int(invested_values.ge(1 - 1e-12).sum()),
        "maximum_event_weight": float(
            pd.to_numeric(daily["event_weight"], errors="raise").max()
        ),
        "duplicate_same_stock_constituent_intervals": int(
            duplicate_stock_intervals
        ),
    }
    return ResearchAggregationResult(
        daily=daily,
        constituents=constituents,
        diagnostics=diagnostics,
        config=asdict(config),
    )
