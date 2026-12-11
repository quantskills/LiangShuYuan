"""Primary event study plus auxiliary calendar-time research aggregation.

The event statistics are the primary result.  The calendar-time series is a
costless, daily-reconstituted factor-style aggregation and must never be
described as a simulated trading strategy or a self-financing backtest.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core import (  # noqa: E402
    DEFAULT_HOLDING_DAYS,
    METHOD_FORWARD_START,
    METHOD_REVISION_CUTOFF,
    OOS_START,
    TRAIN_END,
    TRAIN_START,
    CostConfig,
    DividendArbError,
    canonical_json,
    event_return_frame,
    is_true,
    json_safe,
    normalize_date,
    safe_float,
    summarize_returns,
)
from research import (  # noqa: E402
    ResearchAggregationConfig,
    ResearchAggregationError,
    aggregate_calendar_time_research,
)


DEFAULT_EVENT_HORIZONS = (1, 5, 10, 20)
PRIMARY_ANNUAL_HOLDING_DAYS = 5
DEFAULT_RESEARCH_CONFIG = ResearchAggregationConfig()
RESEARCH_METHODOLOGY = (
    "dynamic_active_event_equal_weight_cap_5pct_costless_daily_reconstitution"
)
RESEARCH_DISCLAIMER = (
    "Auxiliary factor-style calendar-time research aggregation only. It assumes "
    "frictionless daily reconstitution, models no trading or rebalancing costs, "
    "does not represent holdings or trades, and is not a self-financing or "
    "executable strategy backtest."
)


def _cost_config_from_args(args: argparse.Namespace) -> CostConfig:
    return CostConfig(
        commission_buy=args.commission_buy,
        commission_sell=args.commission_sell,
        slippage_buy=args.slippage_buy,
        slippage_sell=args.slippage_sell,
        stamp_tax_before_20230828=args.stamp_tax_before,
        stamp_tax_from_20230828=args.stamp_tax_after,
        dividend_tax_short=args.dividend_tax_short,
        dividend_tax_medium=args.dividend_tax_medium,
        dividend_tax_long=args.dividend_tax_long,
        stamp_tax_override=args.stamp_tax_override,
        dividend_tax_override=args.dividend_tax_override,
    )


def event_statistics(
    events: pd.DataFrame,
    *,
    horizons: Iterable[int] = DEFAULT_EVENT_HORIZONS,
    costs: CostConfig | None = None,
    seed: int = 20260726,
) -> list[dict[str, Any]]:
    """Return independent-event statistics by mode, horizon and sample."""

    costs = costs or CostConfig()
    output: list[dict[str, Any]] = []
    for mode in ("pre", "post"):
        mode_horizons = sorted({int(value) for value in horizons})
        invalid = [
            value
            for value in mode_horizons
            if value < (0 if mode == "pre" else 1) or value > 20
        ]
        if invalid:
            raise DividendArbError(
                f"invalid {mode} event-statistic horizons: {invalid}"
            )
        if mode == "pre" and 0 not in mode_horizons:
            mode_horizons = [0, *mode_horizons]
        for horizon in mode_horizons:
            if horizon < (0 if mode == "pre" else 1):
                continue
            attempted = events.loc[events[f"{mode}_eligible"].map(is_true)].copy()
            requested_suffix = f"d{horizon:02d}"
            attempted = attempted.loc[
                attempted[f"{mode}_entry_date"].astype("string").notna()
                & attempted["data_as_of"].astype("string").notna()
                & attempted[f"{mode}_entry_date"].astype("string").le(
                    attempted["data_as_of"].astype("string")
                )
                & attempted[f"path_date_{requested_suffix}"].astype("string").notna()
                & attempted[f"path_date_{requested_suffix}"].astype("string").le(
                    attempted["data_as_of"].astype("string")
                )
            ]
            returns = event_return_frame(
                events,
                mode=mode,
                holding_days=horizon,
                costs=costs,
                eligible_only=True,
            )
            labels = returns.get("sample", pd.Series(dtype=str))
            samples = {
                "all": returns,
                "rule_period": returns.loc[labels.eq("rule_period")],
                "method_revision_backtest": returns.loc[
                    labels.eq("method_revision_backtest")
                ],
                "forward": returns.loc[labels.eq("forward")],
            }
            attempted_samples = {
                "all": attempted,
                "rule_period": attempted.loc[
                    attempted["ex_date"].astype(str).between(TRAIN_START, TRAIN_END)
                ],
                "method_revision_backtest": attempted.loc[
                    attempted["ex_date"].astype(str).between(
                        OOS_START, METHOD_REVISION_CUTOFF
                    )
                ],
                "forward": attempted.loc[
                    attempted["ex_date"].astype(str).ge(METHOD_FORWARD_START)
                ],
            }
            matured_samples = {
                key: sample.loc[
                    sample["path_date_d20"].astype("string").notna()
                    & sample["path_date_d20"].astype("string").le(
                        sample["data_as_of"].astype("string")
                    )
                ]
                for key, sample in attempted_samples.items()
            }
            for sample_name, sample in samples.items():
                completed_ids = set(
                    sample.get("event_id", pd.Series(dtype=str)).astype(str).tolist()
                )
                matured_ids = set(
                    matured_samples[sample_name]["event_id"].astype(str).tolist()
                )
                unresolved_count = len(matured_ids.difference(completed_ids))
                pending_count = max(
                    0,
                    len(attempted_samples[sample_name])
                    - len(sample)
                    - unresolved_count,
                )
                for return_type in (
                    "gross_return",
                    "tax_adjusted_before_trading_cost_return",
                    "net_return",
                ):
                    summary = summarize_returns(
                        pd.to_numeric(
                            sample.get(return_type, pd.Series(dtype=float)),
                            errors="coerce",
                        ),
                        seed=seed,
                    )
                    output.append(
                        {
                            "mode": mode,
                            "holding_days": horizon,
                            "sample": sample_name,
                            "return_type": return_type.removesuffix("_return"),
                            "attempted_event_count": int(
                                len(attempted_samples[sample_name])
                            ),
                            "unresolved_exit_count": int(unresolved_count),
                            "pending_exit_count": int(pending_count),
                            **summary,
                        }
                    )
    return output


def _primary_annual_row(
    frame: pd.DataFrame,
    *,
    mode: str,
    period: str,
) -> dict[str, Any]:
    """Summarize one independently measured T+5 event group without bootstrap."""

    gross = pd.to_numeric(
        frame.get("gross_return", pd.Series(dtype=float)),
        errors="coerce",
    )
    net = pd.to_numeric(
        frame.get("net_return", pd.Series(dtype=float)),
        errors="coerce",
    )
    if len(frame) and (
        gross.isna().any()
        or net.isna().any()
        or (~np.isfinite(gross)).any()
        or (~np.isfinite(net)).any()
    ):
        raise DividendArbError(
            "primary annual T+5 contains non-finite returns: "
            f"mode={mode}, period={period}"
        )
    if frame.empty:
        return {
            "mode": mode,
            "period": period,
            "event_count": 0,
            "gross_mean": None,
            "net_mean": None,
            "net_median": None,
            "net_std": None,
            "net_win_rate": None,
            "net_q05": None,
            "net_q25": None,
            "net_q75": None,
            "net_q95": None,
            "net_min": None,
            "net_max": None,
        }
    return {
        "mode": mode,
        "period": period,
        "event_count": int(len(frame)),
        "gross_mean": float(gross.mean()),
        "net_mean": float(net.mean()),
        "net_median": float(net.median()),
        "net_std": float(net.std(ddof=1)) if len(net) > 1 else 0.0,
        "net_win_rate": float(net.gt(0).mean()),
        "net_q05": float(net.quantile(0.05)),
        "net_q25": float(net.quantile(0.25)),
        "net_q75": float(net.quantile(0.75)),
        "net_q95": float(net.quantile(0.95)),
        "net_min": float(net.min()),
        "net_max": float(net.max()),
    }


def primary_annual_t5_summary(
    events: pd.DataFrame,
    *,
    costs: CostConfig | None = None,
) -> list[dict[str, Any]]:
    """Return selected-and-eligible T+5 results by ex-date year and overall."""

    costs = costs or CostConfig()
    output: list[dict[str, Any]] = []
    for mode in ("pre", "post"):
        returns = event_return_frame(
            events,
            mode=mode,
            holding_days=PRIMARY_ANNUAL_HOLDING_DAYS,
            costs=costs,
            eligible_only=True,
            selected_only=True,
        )
        if not returns.empty:
            returns = returns.copy()
            returns["_period"] = returns["ex_date"].astype(str).str[:4]
            for period in sorted(returns["_period"].unique().tolist()):
                output.append(
                    _primary_annual_row(
                        returns.loc[returns["_period"].eq(period)],
                        mode=mode,
                        period=str(period),
                    )
                )
        if not returns.empty:
            output.append(
                _primary_annual_row(
                    returns,
                    mode=mode,
                    period="all",
                )
            )
    return output


def descriptive_metrics(
    returns: pd.Series,
    *,
    diagnostics: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Describe a research-index return series without implying tradability."""

    clean = pd.to_numeric(returns, errors="coerce").dropna()
    if clean.empty:
        return {
            "start_date": None,
            "end_date": None,
            "descriptive_total_compounded_return": None,
            "descriptive_annualized_return": None,
            "descriptive_annualized_volatility": None,
            "descriptive_sharpe_zero_cash_rate": None,
            "descriptive_maximum_drawdown": None,
            **dict(diagnostics or {}),
        }
    wealth = (1 + clean).cumprod()
    if (wealth <= 0).any():
        raise ResearchAggregationError("research index became non-positive")
    periods = len(clean)
    total_return = float(wealth.iloc[-1] - 1)
    annualized_return = float(wealth.iloc[-1] ** (252 / periods) - 1)
    volatility = float(clean.std(ddof=1) * math.sqrt(252)) if periods > 1 else 0.0
    annualized_mean = float(clean.mean() * 252)
    sharpe = annualized_mean / volatility if volatility > 0 else None
    drawdown = wealth / pd.concat(
        [pd.Series([1.0]), wealth.reset_index(drop=True)]
    ).cummax().iloc[1:].to_numpy() - 1
    return {
        "start_date": str(clean.index[0]),
        "end_date": str(clean.index[-1]),
        "descriptive_total_compounded_return": total_return,
        "descriptive_annualized_return": annualized_return,
        "descriptive_annualized_volatility": volatility,
        "descriptive_sharpe_zero_cash_rate": (
            float(sharpe) if sharpe is not None else None
        ),
        "descriptive_maximum_drawdown": float(drawdown.min()),
        **dict(diagnostics or {}),
    }


def _research_block_from_daily(
    daily: pd.DataFrame,
    *,
    diagnostics: Mapping[str, Any],
    config: Mapping[str, Any],
) -> dict[str, Any]:
    if daily.empty:
        empty = pd.Series(dtype=float)
        active = pd.Series(dtype=float)
        invested = pd.Series(dtype=float)
    else:
        empty = None
        active = pd.to_numeric(daily["active_event_count"], errors="raise")
        invested = pd.to_numeric(daily["invested_fraction"], errors="raise")
    gross = pd.Series(
        (
            empty
            if empty is not None
            else pd.to_numeric(daily["gross_return"], errors="raise").to_numpy()
        ),
        index=(None if empty is not None else daily["date"].astype(str)),
    )
    tax = pd.Series(
        (
            empty
            if empty is not None
            else pd.to_numeric(
                daily["tax_adjusted_before_trading_cost_return"], errors="raise"
            ).to_numpy()
        ),
        index=(None if empty is not None else daily["date"].astype(str)),
    )
    slice_diagnostics = {
        key: value
        for key, value in diagnostics.items()
        if key
        in {
            "analysis_type",
            "is_simulated_trading_strategy",
            "is_self_financing_portfolio_backtest",
            "daily_reconstitution_assumed",
            "transaction_costs_modeled",
            "rebalancing_costs_modeled",
            "all_active_events_participate",
            "hard_slots",
            "capacity_skipped_event_count",
            "same_stock_events_kept_independent",
        }
    }
    slice_diagnostics.update(
        {
            "first_interval_start_date": (
                str(daily["date"].iloc[0]) if len(daily) else None
            ),
            "last_interval_end_date": (
                str(daily["next_date"].iloc[-1]) if len(daily) else None
            ),
            "calendar_intervals": int(len(daily)),
            "active_intervals": int(active.gt(0).sum()) if len(active) else 0,
            "zero_active_intervals": int(active.eq(0).sum()) if len(active) else 0,
            "average_active_events_all_intervals": (
                float(active.mean()) if len(active) else 0.0
            ),
            "average_active_events_when_active": (
                float(active.loc[active.gt(0)].mean())
                if len(active) and active.gt(0).any()
                else 0.0
            ),
            "maximum_active_events": int(active.max()) if len(active) else 0,
            "average_invested_fraction": (
                float(invested.mean()) if len(invested) else 0.0
            ),
            "maximum_invested_fraction": (
                float(invested.max()) if len(invested) else 0.0
            ),
            "fully_invested_intervals": (
                int(invested.ge(1 - 1e-12).sum()) if len(invested) else 0
            ),
            "maximum_event_weight": (
                float(
                    pd.to_numeric(daily["event_weight"], errors="raise").max()
                )
                if len(daily)
                else 0.0
            ),
        }
    )
    return {
        "disclaimer": RESEARCH_DISCLAIMER,
        "methodology": RESEARCH_METHODOLOGY,
        "weight_rule": "event_weight_t = min(0.05, 1 / N_t)",
        "gross_descriptive_metrics": descriptive_metrics(
            gross, diagnostics=slice_diagnostics
        ),
        "tax_adjusted_before_trading_cost_descriptive_metrics": descriptive_metrics(
            tax, diagnostics=slice_diagnostics
        ),
        "config": dict(config),
    }


def _research_block(result: Any) -> dict[str, Any]:
    block = _research_block_from_daily(
        result.daily,
        diagnostics=result.diagnostics,
        config=result.config,
    )
    block["full_universe_diagnostics"] = dict(result.diagnostics)
    return block


def _calendar_dates(
    events: pd.DataFrame,
    benchmark: pd.DataFrame | None,
    data_as_of: str,
) -> list[str]:
    if (
        benchmark is not None
        and not benchmark.empty
        and {"date", "is_trade"}.issubset(benchmark.columns)
    ):
        values = (
            benchmark.loc[benchmark["is_trade"].map(is_true), "date"]
            .astype(str)
            .loc[lambda values: values.between(TRAIN_START, data_as_of)]
            .tolist()
        )
        if len(values) >= 2:
            return sorted(set(values))
    raise ResearchAggregationError(
        "auxiliary calendar-time research requires a validated exchange "
        "trading calendar in benchmark.parquet (date, is_trade); a generic "
        "weekday calendar is forbidden"
    )


def run_full_analysis(
    events: pd.DataFrame,
    benchmark: pd.DataFrame | None = None,
    *,
    holding_days: int = DEFAULT_HOLDING_DAYS,
    horizons: Iterable[int] = DEFAULT_EVENT_HORIZONS,
    costs: CostConfig | None = None,
    research_config: ResearchAggregationConfig | None = None,
    artifact_sink: dict[str, list[pd.DataFrame]] | None = None,
) -> dict[str, Any]:
    """Run the primary event study and auxiliary non-simulation aggregation."""

    costs = costs or CostConfig()
    research_config = research_config or DEFAULT_RESEARCH_CONFIG
    research_config.validate()
    stats = event_statistics(events, horizons=horizons, costs=costs)
    primary_annual = primary_annual_t5_summary(events, costs=costs)
    as_of_values = [
        normalize_date(value)
        for value in events.get("data_as_of", pd.Series(dtype=str)).tolist()
    ]
    data_as_of = max(value for value in as_of_values if value)
    calendar = _calendar_dates(events, benchmark, data_as_of)
    modes: dict[str, Any] = {}
    warnings = [
        "Pandadata snapshot enforces announcement availability but does not expose "
        "a complete revision timestamp chain for amended dividend terms.",
        RESEARCH_DISCLAIMER,
        "The dynamic N_t aggregation deliberately ignores all transaction and "
        "daily reconstitution costs; do not interpret its index metrics as "
        "achievable portfolio performance.",
    ]
    sample_windows: dict[str, tuple[str, str]] = {
        "rule_period": (TRAIN_START, TRAIN_END)
    }
    if data_as_of >= OOS_START:
        sample_windows["method_revision_backtest"] = (
            OOS_START,
            min(data_as_of, METHOD_REVISION_CUTOFF),
        )
    if data_as_of >= METHOD_FORWARD_START:
        sample_windows["forward"] = (METHOD_FORWARD_START, data_as_of)

    for mode in ("pre", "post"):
        full = aggregate_calendar_time_research(
            events,
            calendar_dates=calendar,
            mode=mode,
            holding_days=holding_days,
            costs=costs,
            config=research_config,
            event_start_date=None,
            event_end_date=None,
            selected_only=True,
        )
        if artifact_sink is not None:
            artifact_sink.setdefault("daily", []).append(full.daily)
            artifact_sink.setdefault("constituents", []).append(full.constituents)
        samples: dict[str, Any] = {}
        for sample_name, (start_date, end_date) in sample_windows.items():
            sample_daily = full.daily.loc[
                full.daily["date"].astype(str).between(start_date, end_date)
            ].copy()
            samples[sample_name] = _research_block_from_daily(
                sample_daily,
                diagnostics=full.diagnostics,
                config=full.config,
            )
        modes[mode] = {
            "holding_days": holding_days,
            **_research_block(full),
            "sample_aggregations": samples,
        }
    for item in stats:
        unresolved = int(item.get("unresolved_exit_count") or 0)
        if (
            int(item.get("holding_days") or -1) == 20
            and item.get("return_type") == "net"
            and unresolved > 0
        ):
            warnings.append(
                "event_statistics D20 unresolved exits: "
                f"mode={item.get('mode')}, sample={item.get('sample')}, "
                f"count={unresolved}; undefined terminal returns are excluded"
            )
    if data_as_of < METHOD_FORWARD_START:
        warnings.append(
            f"no forward sample: data_as_of precedes {METHOD_FORWARD_START}"
        )
    elif not any(
        item.get("sample") == "forward"
        and item.get("return_type") == "net"
        and int(item.get("sample_count") or 0) > 0
        for item in stats
    ):
        warnings.append(
            "forward monitoring has started but no matching event has completed "
            "the requested event horizon"
        )
    return json_safe(
        {
            "analysis_schema_version": "3.0.0",
            "primary_result": {
                "type": "independent_event_study",
                "description": (
                    "Each event is evaluated independently of capital paths; gross "
                    "and net returns include the declared event-level assumptions."
                ),
            },
            "auxiliary_result": {
                "type": "calendar_time_research_aggregation",
                "is_simulated_strategy_backtest": False,
                "disclaimer": RESEARCH_DISCLAIMER,
            },
            "assumptions": {
                "event_costs": asdict(costs),
                "research_config": asdict(research_config),
                "research_weight_rule": "min(0.05, 1 / active_event_count)",
                "all_active_events_participate": True,
                "hard_slots": False,
                "same_stock_events_kept_independent": True,
                "research_daily_reconstitution": True,
                "research_transaction_costs_modeled": False,
                "research_rebalancing_costs_modeled": False,
                "event_mean_confidence_interval": {
                    "method": "iid_event_bootstrap_percentile",
                    "confidence": 0.95,
                    "iterations": 2000,
                    "random_seed": 20260726,
                    "interpretation": (
                        "reproducible sampling-uncertainty diagnostic; not a "
                        "guaranteed return range"
                    ),
                    "limitation": (
                        "same-date and repeated-issuer dependence can make this "
                        "interval too narrow"
                    ),
                },
            },
            "event_statistics": stats,
            "primary_annual_t5": primary_annual,
            "calendar_time_research": {
                "disclaimer": RESEARCH_DISCLAIMER,
                "methodology": RESEARCH_METHODOLOGY,
                "modes": modes,
            },
            "sample_boundaries": {
                "rule_period_start": TRAIN_START,
                "rule_period_end": TRAIN_END,
                "method_revision_backtest_start": OOS_START,
                "method_revision_cutoff": METHOD_REVISION_CUTOFF,
                "new_prospective_start": METHOD_FORWARD_START,
                "forward_available_through": (
                    data_as_of if data_as_of >= METHOD_FORWARD_START else None
                ),
            },
            "warnings": warnings,
        }
    )


def _pct(value: Any) -> str:
    number = safe_float(value)
    return "N/A" if number is None else f"{number:.2%}"


def _num(value: Any, digits: int = 3) -> str:
    number = safe_float(value)
    return "N/A" if number is None else f"{number:.{digits}f}"


def render_markdown_report(
    analysis: Mapping[str, Any],
    *,
    data_as_of: str,
    row_count: int,
    thresholds: Mapping[str, float] | None = None,
) -> str:
    """Render a concise report with the event study clearly first."""

    lines = [
        "# A股除息前后事件研究报告",
        "",
        f"- 数据截止：{data_as_of}",
        f"- 标准事件数：{row_count:,}",
        "- 主结果：逐事件独立回测，不受组合资金路径影响",
        "- 主结果样本：通过现金事件、信息可得性、流动性与入场可成交性校验且满足固定2%默认规则的事件；每个事件独立计量",
        "- 辅助结果：动态 N_t 日历时间研究聚合",
        "- 辅助事件集合：当日全部活跃、合格且满足固定2%门槛的事件；无槽位、无优先级、无事件跳过；同股票重叠事件按 event_id 独立计数",
        "- 辅助收益区间：当日未复权开盘到下一交易日未复权开盘；端点缺精确价格即失败，禁止前向填价",
        f"- 辅助权重：每个活跃事件 `min(5%, 1/N_t)`，总研究敞口为 `N_t × 权重`，余下为现金",
        "- 辅助聚合每日无成本重构，不计佣金、滑点、印花税或再平衡成本",
        "",
    ]
    if thresholds:
        lines.extend(
            [
                f"- 抢权默认门槛：{_pct(thresholds.get('pre'))}",
                f"- 填权默认门槛：{_pct(thresholds.get('post'))}",
                "",
            ]
        )
    lines.extend(
        [
            "## 主结果：逐事件 T+5 年度统计",
            "",
            "按除息日年份统计；全期间一行由全部完成事件直接重新汇总。",
            "",
        ]
    )
    annual_rows = analysis.get("primary_annual_t5", [])
    for mode, label in (("pre", "抢权含息（pre）"), ("post", "除息后填权（post）")):
        lines.extend(
            [
                f"### {label}",
                "",
                "| 年度 | 事件数 | 平均毛收益 | 平均净收益 | 净收益中位数 | 净收益标准差 | 净收益胜率 | 净收益5%分位 | 25%分位 | 75%分位 | 95%分位 | 最大亏损 | 最大盈利 |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for item in annual_rows:
            if item.get("mode") != mode:
                continue
            period = (
                "全期间" if item.get("period") == "all" else item.get("period")
            )
            lines.append(
                "| {period} | {count} | {gross_mean} | {net_mean} | "
                "{net_median} | {net_std} | {net_win_rate} | {net_q05} | "
                "{net_q25} | {net_q75} | {net_q95} | {net_min} | {net_max} |".format(
                    period=period,
                    count=int(item.get("event_count") or 0),
                    gross_mean=_pct(item.get("gross_mean")),
                    net_mean=_pct(item.get("net_mean")),
                    net_median=_pct(item.get("net_median")),
                    net_std=_pct(item.get("net_std")),
                    net_win_rate=_pct(item.get("net_win_rate")),
                    net_q05=_pct(item.get("net_q05")),
                    net_q25=_pct(item.get("net_q25")),
                    net_q75=_pct(item.get("net_q75")),
                    net_q95=_pct(item.get("net_q95")),
                    net_min=_pct(item.get("net_min")),
                    net_max=_pct(item.get("net_max")),
                )
            )
        lines.append("")
    lines.extend(
        [
            "## 辅助结果：动态 N_t 日历时间研究聚合",
            "",
            "> 该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。",
            "",
            "![动态 N_t 日历时间研究聚合](research_aggregation.svg)",
            "",
        ]
    )
    modes = analysis.get("calendar_time_research", {}).get("modes", {})
    for mode, label in (("pre", "抢权含息"), ("post", "除息后填权")):
        item = modes.get(mode, {})
        gross = item.get("gross_descriptive_metrics", {})
        tax = item.get(
            "tax_adjusted_before_trading_cost_descriptive_metrics", {}
        )
        universe = item.get("full_universe_diagnostics", {})
        lines.extend(
            [
                f"### {label}",
                "",
                f"- 冻结规则选中 / 可观察事件：{universe.get('selected_event_count', 0)} / {universe.get('observable_event_count', 0)}",
                f"- 活跃事件区间 / 全区间：{gross.get('active_intervals', 0)} / {gross.get('calendar_intervals', 0)}",
                f"- 平均 / 最大活跃事件数：{_num(gross.get('average_active_events_all_intervals'))} / {gross.get('maximum_active_events', 0)}",
                f"- 平均 / 最大研究敞口：{_pct(gross.get('average_invested_fraction'))} / {_pct(gross.get('maximum_invested_fraction'))}",
                f"- 零活跃事件区间：{gross.get('zero_active_intervals', 0)}",
                f"- 毛口径描述性累计指数变化：{_pct(gross.get('descriptive_total_compounded_return'))}",
                f"- 税后现金、交易成本前描述性累计指数变化：{_pct(tax.get('descriptive_total_compounded_return'))}",
                f"- 税后现金、交易成本前描述性最大回撤：{_pct(tax.get('descriptive_maximum_drawdown'))}",
                "",
            ]
        )
    warnings = [
        warning
        for warning in analysis.get("warnings", [])
        if str(warning) != RESEARCH_DISCLAIMER
        and not str(warning).startswith(
            (
                "event_statistics D20 unresolved exits:",
                "no forward sample:",
                "forward monitoring has started",
                "The dynamic N_t aggregation deliberately ignores",
            )
        )
    ]
    if warnings:
        lines.extend(["## 警告", ""])
        lines.extend(f"- {warning}" for warning in warnings)
        lines.append("")
    return "\n".join(lines)


def _svg_points(
    dates: pd.Series,
    values: pd.Series,
    *,
    x0: float,
    y0: float,
    width: float,
    height: float,
    date_min: pd.Timestamp,
    date_max: pd.Timestamp,
    value_min: float,
    value_max: float,
) -> str:
    date_span = max((date_max - date_min).days, 1)
    value_span = max(value_max - value_min, 1e-12)
    points = []
    for raw_date, raw_value in zip(dates, values):
        date = pd.to_datetime(raw_date, format="%Y%m%d", errors="coerce")
        value = safe_float(raw_value)
        if pd.isna(date) or value is None:
            continue
        x = x0 + width * (date - date_min).days / date_span
        y = y0 + height * (value_max - value) / value_span
        points.append(f"{x:.2f},{y:.2f}")
    return " ".join(points)


def render_research_svg(daily: pd.DataFrame) -> str:
    """Render the auxiliary research index with an explicit non-backtest label."""

    if daily.empty:
        raise DividendArbError("cannot render empty research aggregation")
    frame = daily.copy()
    frame["date_ts"] = pd.to_datetime(
        frame["date"], format="%Y%m%d", errors="coerce"
    )
    frame = frame.dropna(subset=["date_ts"]).sort_values(["mode", "date_ts"])
    date_min = frame["date_ts"].min()
    date_max = frame["date_ts"].max()
    width, height = 1400, 790
    left, right, top, panel_h, gap = 90, 35, 75, 175, 45
    plot_w = width - left - right
    colors = {"pre": "#2563eb", "post": "#dc2626"}
    panels = [
        (
            "tax_adjusted_before_trading_cost_index",
            "税后现金、交易成本前研究指数（初始=1）",
        ),
        ("active_event_count", "区间起点活跃事件数 N_t"),
        ("invested_fraction", "研究敞口 N_t × min(5%, 1/N_t)"),
    ]
    pieces = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<style>text{font-family:Arial,"Microsoft YaHei",sans-serif;fill:#0f172a}.small{font-size:12px}.title{font-size:22px;font-weight:700}.panel{font-size:14px;font-weight:600}.warn{font-size:14px;font-weight:700;fill:#b91c1c}</style>',
        '<text x="90" y="30" class="title">动态 N_t 日历时间研究聚合</text>',
        '<text x="90" y="54" class="warn">该结果是每日按交易机会再平衡计算，类似因子研究，展示策略的大致情况，仅供参考，非可执行仿真回测。</text>',
        '<text x="940" y="30" class="small">蓝：抢权含息　红：除息后填权</text>',
    ]
    forward_date = pd.Timestamp(METHOD_FORWARD_START)
    span_days = max((date_max - date_min).days, 1)
    forward_x = left + plot_w * (forward_date - date_min).days / span_days
    for panel_index, (column, label) in enumerate(panels):
        y0 = top + panel_index * (panel_h + gap)
        values = pd.to_numeric(frame[column], errors="coerce")
        minimum = min(float(values.min()), 0.0)
        maximum = max(float(values.max()), 1.0 if column != "active_event_count" else 1.0)
        pieces.extend(
            [
                f'<text x="{left}" y="{y0 - 9}" class="panel">{html.escape(label)}</text>',
                f'<rect x="{left}" y="{y0}" width="{plot_w}" height="{panel_h}" fill="#f8fafc" stroke="#cbd5e1"/>',
            ]
        )
        if date_min <= forward_date <= date_max:
            pieces.append(
                f'<line x1="{forward_x:.2f}" y1="{y0}" x2="{forward_x:.2f}" y2="{y0 + panel_h}" stroke="#059669" stroke-width="1.2" stroke-dasharray="3 3"/>'
            )
        for mode in ("pre", "post"):
            sample = frame.loc[frame["mode"].eq(mode)]
            points = _svg_points(
                sample["date"],
                pd.to_numeric(sample[column], errors="coerce"),
                x0=left,
                y0=y0,
                width=plot_w,
                height=panel_h,
                date_min=date_min,
                date_max=date_max,
                value_min=minimum,
                value_max=maximum,
            )
            pieces.append(
                f'<polyline points="{points}" fill="none" stroke="{colors[mode]}" stroke-width="1.4"/>'
            )
        pieces.extend(
            [
                f'<text x="{left - 8}" y="{y0 + 5}" text-anchor="end" class="small">{maximum:.2f}</text>',
                f'<text x="{left - 8}" y="{y0 + panel_h}" text-anchor="end" class="small">{minimum:.2f}</text>',
                f'<text x="{left}" y="{y0 + panel_h + 18}" class="small">{date_min.strftime("%Y-%m-%d")}</text>',
                f'<text x="{left + plot_w}" y="{y0 + panel_h + 18}" text-anchor="end" class="small">{date_max.strftime("%Y-%m-%d")}</text>',
            ]
        )
    pieces.append("</svg>")
    return "\n".join(pieces)


def write_research_artifacts(
    artifact_sink: Mapping[str, list[pd.DataFrame]],
    output_dir: Path,
) -> dict[str, Path]:
    """Write verified research-only daily and constituent audit artifacts."""

    output_dir.mkdir(parents=True, exist_ok=True)
    daily = pd.concat(artifact_sink.get("daily", []), ignore_index=True)
    constituents = pd.concat(
        artifact_sink.get("constituents", []), ignore_index=True
    )
    if daily.empty:
        raise DividendArbError("research_daily artifact is empty")
    if constituents.empty:
        raise DividendArbError("research_constituents artifact is empty")
    daily = daily.sort_values(["mode", "date", "next_date"]).reset_index(drop=True)
    constituents = constituents.sort_values(
        ["mode", "date", "ts_code", "event_id"]
    ).reset_index(drop=True)
    if daily.duplicated(["mode", "date"]).any():
        raise DividendArbError("research_daily contains duplicate mode/date keys")
    if constituents.duplicated(["mode", "date", "event_id"]).any():
        raise DividendArbError(
            "research_constituents contains duplicate mode/date/event_id keys"
        )
    daily_path = output_dir / "research_daily.parquet"
    constituents_path = output_dir / "research_constituents.parquet"
    svg_path = output_dir / "research_aggregation.svg"
    daily.to_parquet(daily_path, engine="pyarrow", compression="zstd", index=False)
    constituents.to_parquet(
        constituents_path, engine="pyarrow", compression="zstd", index=False
    )
    reread_daily = pd.read_parquet(daily_path, engine="pyarrow")
    reread_constituents = pd.read_parquet(constituents_path, engine="pyarrow")
    if len(reread_daily) != len(daily) or len(reread_constituents) != len(
        constituents
    ):
        raise DividendArbError("research Parquet row-count mismatch after reread")
    svg_path.write_text(render_research_svg(daily), encoding="utf-8", newline="\n")
    return {
        "daily": daily_path,
        "constituents": constituents_path,
        "svg": svg_path,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument(
        "--benchmark",
        type=Path,
        required=True,
        help="validated exchange calendar plus optional benchmark prices",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--holding-days", type=int, default=DEFAULT_HOLDING_DAYS)
    parser.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--commission-buy", type=float, default=0.0003)
    parser.add_argument("--commission-sell", type=float, default=0.0003)
    parser.add_argument("--slippage-buy", type=float, default=0.0005)
    parser.add_argument("--slippage-sell", type=float, default=0.0005)
    parser.add_argument("--stamp-tax-before", type=float, default=0.0010)
    parser.add_argument("--stamp-tax-after", type=float, default=0.0005)
    parser.add_argument("--dividend-tax-short", type=float, default=0.20)
    parser.add_argument("--dividend-tax-medium", type=float, default=0.10)
    parser.add_argument("--dividend-tax-long", type=float, default=0.00)
    parser.add_argument("--stamp-tax-override", type=float)
    parser.add_argument("--dividend-tax-override", type=float)
    args = parser.parse_args(argv)
    try:
        events = pd.read_parquet(args.database, engine="pyarrow")
        benchmark = pd.read_parquet(args.benchmark, engine="pyarrow")
        sink: dict[str, list[pd.DataFrame]] = {}
        analysis = run_full_analysis(
            events,
            benchmark,
            holding_days=args.holding_days,
            horizons=args.horizons,
            costs=_cost_config_from_args(args),
            research_config=ResearchAggregationConfig(),
            artifact_sink=sink,
        )
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "metrics.json").write_text(
            canonical_json(analysis) + "\n", encoding="utf-8", newline="\n"
        )
        as_of = str(events["data_as_of"].max())
        (args.output_dir / "backtest_report.md").write_text(
            render_markdown_report(
                analysis,
                data_as_of=as_of,
                row_count=len(events),
            ),
            encoding="utf-8",
            newline="\n",
        )
        write_research_artifacts(sink, args.output_dir)
        print(canonical_json({"status": "ok", "data_as_of": as_of}))
        return 0
    except DividendArbError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
