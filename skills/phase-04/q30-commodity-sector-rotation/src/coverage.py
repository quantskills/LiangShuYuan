"""板块内轮动的点时**结构**覆盖矩阵；不会认证任何自填的来源发布日期。"""
from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Iterable, Mapping, Sequence

from .sector import SectorMembership
from .signal import DominantRecord, signal_at


def assess_coverage(dates: Sequence[str], oos_start: str,
                    memberships: Iterable[SectorMembership],
                    dominant: Iterable[DominantRecord],
                    settlement: Mapping[tuple[str, str], float],
                    sectors: Sequence[str], *,
                    min_oos_days: int = 252,
                    min_weekly_rate: float = .8) -> dict:
    """只测试预冻结三板块/三合格品种/60收益/252 OOS 的结构可行性。

    周期为所有提供的共同交易日之自然周最后一个 t，t+1 执行；首个 OOS
    执行日必须排在至少 61 个暖机结算观测之后。所有缺板块周均计入分母。
    返回结构通过也不证明真实发布、费用、撮合；绝不自动开启正式回测。
    """
    if len(sectors) < 3 or len(set(sectors)) != len(sectors):
        raise ValueError("研究协议至少冻结三个不重复板块")
    if min_oos_days < 252 or not isfinite(min_weekly_rate) or not 0 < min_weekly_rate <= 1:
        raise ValueError("OOS 不少于 252 天且周覆盖率在 (0,1] 内")
    if dates != sorted(set(dates)):
        raise ValueError("交易日期必须唯一且升序")
    try:
        all_dates = [datetime.strptime(d, "%Y%m%d").date() for d in dates]
        start = datetime.strptime(oos_start, "%Y%m%d").date()
        if any(x.strftime("%Y%m%d") != d for x, d in zip(all_dates, dates)) or start.strftime("%Y%m%d") != oos_start:
            raise ValueError("日期应为真实 YYYYMMDD 日历日")
    except (ValueError, TypeError) as exc:
        raise ValueError("日期应为真实 YYYYMMDD 日历日") from exc
    oos_days = [d for d in dates if d >= oos_start]
    issues: list[str] = []
    if len(oos_days) < min_oos_days:
        issues.append(f"OOS_DAYS: {len(oos_days)} < {min_oos_days}")
    if not oos_days or dates.index(oos_days[0]) < 61:
        issues.append("WARMUP: OOS 首个执行日前至少 61 个结算观测")
    # 仅取 t 在该共同交易日自然周内的最后一个日期，且 t+1 属于 OOS。
    schedule: list[int] = []
    for i in range(60, len(dates) - 1):
        if dates[i + 1] < oos_start:
            continue
        current_week = all_dates[i].isocalendar()[:2]
        next_week = all_dates[i + 1].isocalendar()[:2]
        if next_week != current_week:
            schedule.append(i)
    if not schedule:
        issues.append("WEEKLY: 没有可用的周最后决策日和次一交易日")
    members = list(memberships)
    mains = list(dominant)
    detail = []
    for index in schedule:
        signal = signal_at(dates, index, members, mains, settlement, sectors)
        qualified = {board: signal.pairs[board] is not None for board in sectors}
        detail.append({"decision_date": signal.decision_date,
                       "execution_date": signal.execution_date,
                       "eligible_boards": qualified,
                       "all_boards_eligible": all(qualified.values()),
                       "reason_codes": {f"{exchange}:{symbol}": reason
                                        for (exchange, symbol), reason in signal.reasons.items()}})
    eligible_weeks = sum(day["all_boards_eligible"] for day in detail)
    fraction = eligible_weeks / len(detail) if detail else 0.0
    if fraction < min_weekly_rate:
        issues.append(f"WEEKLY_COVERAGE: {eligible_weeks}/{len(detail)} = {fraction:.4f} < {min_weekly_rate:.4f}")
    return {"structural_coverage_pass": not issues,
            "source_semantics_verified": False, "ready_for_formal_backtest": False,
            "oos_execution_days": len(oos_days), "eligible_weeks": eligible_weeks,
            "scheduled_weeks": len(detail), "weekly_rate": fraction,
            "weekly_matrix": detail, "issues": issues}
