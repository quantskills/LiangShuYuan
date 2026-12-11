# API 指南 · 策略放行协议（skill-strategy-gate）

## 输入字段（策略回测指标 dict，12 字段）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| name | str | 否 | 策略名，默认"未命名策略" |
| signal_time | str | 是 | 信号时点，如 "T日收盘" |
| trade_time | str | 是 | 成交时点，如 "T+1日开盘" |
| price_used | str | 是 | 成交价类型，`open` / `close` |
| t_stat | float | 是 | 收益 t 值 |
| p_value | float | 是 | 收益 p 值，范围 [0,1] |
| annual_excess | float | 是 | 年化超额（小数，0.20=20%） |
| turnover | float | 是 | 年换手倍数（≥0） |
| cost_per_side | float | 是 | 单边成本（小数，0.0015=0.15%） |
| in_sample | float | 是 | 样本内收益（小数） |
| oos | float | 是 | 样本外收益（小数） |
| universe_has_delisted | bool | 是 | 回测池是否含退市股 |
| scaling | str | 是 | 缩放方式 `rolling`/`expanding`/`full_sample`/`none` |

## 输出

`gate(strategy)` 返回 `(verdict, findings)`：

- `verdict`：`pass`（放行）/ `reject`（拒绝）/ `insufficient`（证据不足）
- `findings`：6 条记录，每条 `{check, status, evidence}`，`status` ∈ {pass, reject, insufficient}

## 断点口径（6 检测器阈值）

| 检测器 | 拒绝阈值 | 依据 |
|---|---|---|
| 前视偏差 | signal_time == trade_time 且 price_used == close | 收盘信号无法当日收盘价成交 |
| 统计不显著 | t < 1.96 或 p > 0.05 | 双尾 5% 显著性 |
| 忽略交易成本 | annual_excess <= turnover × cost_per_side × 2 | 双边成本覆盖 |
| 过拟合 | in_sample > 0 且 oos < 0 且落差 > 30% | 样本内外方向反转 |
| 幸存者偏差 | universe_has_delisted == False | 回测池剔除退市股 |
| 数据泄漏 | scaling == full_sample | 使用未来统计量 |

## 三态合并规则

1. 任一检测 `reject` → 整体 `reject`
2. 无 `reject` 但存在 `insufficient` → 整体 `insufficient`
3. 全部 `pass` → 整体 `pass`

## 调用方式

```python
# 直接调核心
from scripts.gate import gate
verdict, findings = gate(strategy_dict)

# 走 BUILD 编排（产 parquet + HTML）
from scripts.build import run
out = run(strategy_list, config={"write": True})
```

## 依赖

- 核心 `gate.py`：纯 Python 零依赖
- `build.py` / `validate_build.py` / `render.py`：需 `pandas` + `pyarrow`
