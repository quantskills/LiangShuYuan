# -*- coding: utf-8 -*-
"""
skill-strategy-gate / 策略放行协议
数据源：策略上线审核的「冻结案例集」与策略指标输入校验。
不依赖外部行情接口；案例集为预先冻结的缺陷/正常/修复样本（见 gate.py）。
"""

from __future__ import annotations

from typing import Any

import gate as G  # noqa: E402

# 策略字段规范（与 gate.py 的 6 个检测器一一对应）
REQUIRED_FIELDS = {
    "signal_time": (str,),            # 信号时点
    "trade_time": (str,),             # 成交时点
    "price_used": (str,),             # 成交价类型（open/close）
    "t_stat": (int, float),           # 收益 t 值
    "p_value": (int, float),          # 收益 p 值
    "annual_excess": (int, float),    # 年化超额
    "turnover": (int, float),         # 年换手倍数
    "cost_per_side": (int, float),    # 单边成本
    "in_sample": (int, float),        # 样本内收益
    "oos": (int, float),              # 样本外收益
    "universe_has_delisted": (bool,), # 回测池是否含退市股
    "scaling": (str,),                # 特征缩放方式
}

OPTIONAL_FIELDS = {
    "name": (str,),
}


def validate_strategy(strategy: Any) -> dict:
    """校验单个策略输入：必填字段缺失/类型错误时抛出明确异常。"""
    if strategy is None:
        raise ValueError("策略不能为 None")
    if not isinstance(strategy, dict):
        raise TypeError(f"策略必须是 dict，收到 {type(strategy)}")

    for key, types in REQUIRED_FIELDS.items():
        if key not in strategy:
            raise ValueError(f"缺少必填字段: {key}")
        if not isinstance(strategy[key], types):
            raise TypeError(
                f"字段 {key} 类型错误：期望 {types}，收到 {type(strategy[key])}"
            )

    # 数值范围粗校验（防明显脏数据）
    p = strategy["p_value"]
    if not (0.0 <= p <= 1.0):
        raise ValueError(f"p_value 应在 [0,1]，收到 {p}")
    if strategy["turnover"] < 0:
        raise ValueError(f"turnover 应 ≥ 0，收到 {strategy['turnover']}")

    out = dict(strategy)
    out.setdefault("name", "未命名策略")
    return out


def load_cases() -> list[tuple[str, dict]]:
    """加载冻结案例集，返回 [(case_type, strategy), ...]。
    case_type ∈ {defect(标准缺陷), edge(边界缺陷/漏报验证), normal(正常), fixed(修复)}。"""
    cases = []
    for d in G.DEFECTS:
        cases.append(("defect", dict(d)))
    for e in G.EDGE_DEFECTS:
        cases.append(("edge", dict(e)))
    for n in G.NORMALS:
        cases.append(("normal", dict(n)))
    for f in G.FIXED_CASES:
        cases.append(("fixed", dict(f)))
    return cases
