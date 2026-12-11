# -*- coding: utf-8 -*-
"""策略打分 —— 指标输入 schema 与校验（纯函数，零 IO）。

策略打分 agent 的「数据源」是策略回测指标，而非外部行情接口。
本模块定义标准指标字典的字段规范、校验函数，以及内置演示样例。

字段规范（与 strategy_score.py 的六维评分卡一一对应）：
  收益质量：ann_return / ann_excess / calmar
  风险控制：max_drawdown / sharpe / volatility
  稳定性  ：win_rate / profit_factor / max_consec_loss
  显著性  ：t_stat / p_value / n_samples / out_sample
  稳健性  ：year_consistency / param_sensitivity
  容量成本：turnover / cost_sensitivity / capacity
"""

from __future__ import annotations

from typing import Any

# 必填指标：缺失则校验报错
REQUIRED_METRICS = {
    "ann_return": (int, float),      # 年化收益（小数，如 0.30 = 30%）
    "max_drawdown": (int, float),    # 最大回撤（负值，如 -0.35）
    "sharpe": (int, float),          # 夏普比率
    "win_rate": (int, float),        # 胜率（小数，如 0.55）
    "t_stat": (int, float),          # 收益 t 值
    "p_value": (int, float),         # 收益 p 值
    "n_samples": (int,),             # 样本量
}

# 可选指标：缺失用评分引擎默认值
OPTIONAL_METRICS = {
    "name": (str,),
    "description": (str,),
    "ann_excess": (int, float),
    "calmar": (int, float),
    "volatility": (int, float),
    "profit_factor": (int, float),
    "max_consec_loss": (int,),
    "out_sample": (str,),
    "year_consistency": (int, float),
    "param_sensitivity": (str,),
    "turnover": (str,),
    "cost_sensitivity": (int, float),
    "capacity": (str,),
}

# 内置演示样例：①理想多因子策略（正样本） ②龙虎榜跟榜策略（负样本，上一期真实回测）
DEMO_STRATEGIES = [
    {
        "name": "演示：多因子中性策略",
        "description": "横截面多因子中性化组合，样本外多段验证",
        "ann_return": 0.22, "ann_excess": 0.12, "calmar": 1.8,
        "max_drawdown": -0.12, "sharpe": 1.6, "volatility": 0.14,
        "win_rate": 0.56, "profit_factor": 1.7, "max_consec_loss": 5,
        "t_stat": 3.2, "p_value": 0.002, "n_samples": 3000, "out_sample": "多段",
        "year_consistency": 0.8, "param_sensitivity": "稳健",
        "turnover": "中", "cost_sensitivity": 0.75, "capacity": "大",
    },
    {
        "name": "龙虎榜机构+游资共振跟榜策略",
        "description": "上一期回测真实指标：T+1开盘价买入，持有至T+5",
        "ann_return": -0.38, "ann_excess": 0.0035, "calmar": -0.5,
        "max_drawdown": -0.45, "sharpe": -1.1, "volatility": 0.35,
        "win_rate": 0.415, "profit_factor": 0.8, "max_consec_loss": 12,
        "t_stat": 1.75, "p_value": 0.08, "n_samples": 680, "out_sample": "无",
        "year_consistency": 0.0, "param_sensitivity": "敏感",
        "turnover": "高", "cost_sensitivity": 0.15, "capacity": "中",
    },
]


def validate_metrics(metrics: Any) -> dict:
    """校验策略指标输入：必填字段缺失/类型错误时抛出明确异常。"""
    if metrics is None:
        raise ValueError("策略指标不能为 None")
    if not isinstance(metrics, dict):
        raise TypeError(f"策略指标必须是 dict，收到 {type(metrics)}")

    for key, types in REQUIRED_METRICS.items():
        if key not in metrics:
            raise ValueError(f"缺少必填指标: {key}")
        if not isinstance(metrics[key], types):
            raise TypeError(
                f"指标 {key} 类型错误：期望 {types}，收到 {type(metrics[key])}"
            )

    # 数值范围粗校验（防明显脏数据）
    wr = metrics["win_rate"]
    if not (0.0 <= wr <= 1.0):
        raise ValueError(f"win_rate 应在 [0,1]，收到 {wr}")
    p = metrics["p_value"]
    if not (0.0 <= p <= 1.0):
        raise ValueError(f"p_value 应在 [0,1]，收到 {p}")
    if metrics["n_samples"] < 1:
        raise ValueError(f"n_samples 应 ≥ 1，收到 {metrics['n_samples']}")

    # 补全可选字段默认值（保证评分引擎输入完整）
    out = dict(metrics)
    out.setdefault("name", "未命名策略")
    out.setdefault("description", "")
    out.setdefault("ann_excess", 0.0)
    out.setdefault("calmar", 0.0)
    out.setdefault("volatility", 0.30)
    out.setdefault("profit_factor", 1.0)
    out.setdefault("max_consec_loss", 8)
    out.setdefault("out_sample", "无")
    out.setdefault("year_consistency", 0.5)
    out.setdefault("param_sensitivity", "中等")
    out.setdefault("turnover", "中")
    out.setdefault("cost_sensitivity", 0.7)
    out.setdefault("capacity", "中")
    return out


def load_demo_strategies() -> list[dict]:
    """返回内置演示样例（不联网）。"""
    return [dict(m) for m in DEMO_STRATEGIES]
