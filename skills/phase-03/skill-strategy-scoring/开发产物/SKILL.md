---
name: skill-strategy-scoring
description: 当需要评估一个交易策略的好坏（策略体检/策略打分/策略评级）时，使用此 skill。输入策略回测指标，用六维评分卡输出 0-100 综合分 + A/B/C/D 评级 + 六维得分 + 逐条可解释诊断，并落地生产 parquet 供 agent 读取。
tags: [quant, build, development, strategy, scoring, backtest, risk]
---

# 策略打分（策略体检报告）

## 工具定位
- 工具类型：评估型 BUILD
- 解决问题：把"拍脑袋看收益曲线"替换为可复现、可复核的六维评分卡，量化策略好坏
- 使用对象：agent / Alpha / 人工复盘
- 作业编号：EVO forge 交付（策略打分 agent）

## 数据现实（输入是回测指标，非原始行情）

本 skill **不拉行情**。输入是上游已算好的回测统计量（年化/回撤/夏普/胜率/t值/p值/样本量等）。这避免了评分环节重复拉数，也让评分可复现。

## 核心框架

```
策略回测指标 dict（见 datasource.py 字段规范）
   ↓ ① validate_metrics：必填/类型/范围校验
   ↓ ② score_strategy：六维评分卡逐维打分（strategy_score.py）
   ↓ ③ 加权合成 0-100 + 评级 A/B/C/D
   ↓ ④ _diagnose：逐条硬伤诊断（t/p/胜率/成本）
   ↓ ⑤ BUILD 生产 parquet + HTML 看板
```

### 模块职责

| 模块 | 职责 |
|---|---|
| `strategy_score.py` | 六维评分卡核心：`score_strategy` / `format_report` / 各维度打分（纯函数零 IO） |
| `datasource.py` | 指标 schema、`validate_metrics`、`load_demo_strategies`（内置正/负样本） |
| `render.py` | `sample_dashboard.html` 暗色看板（六维条形图 + 评级分布） |
| `build.py` | `run` / `validate_input` / CLI 入口 |

## 适用场景
- 当用户给出策略回测指标，要求评估策略好坏时
- 当上游 agent 需要策略评分作为信号过滤/风控门槛时
- 当需要批量对比多个策略、输出评级榜单时

## 输入
标准指标字典（必填 7 项 + 可选 15 项，见 `references/api_guide.md`）。

## 输出

| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | str | 结果生成日期 |
| build_id | str | 固定 `SSS` |
| build_name | str | 固定 `strategy-scoring` |
| target_id | str | 策略名（主键） |
| result_type | str | 固定 `strategy_score` |
| result_value | float | 综合分 0-100 |
| rating | str | A/B/C/D |
| ann_return / max_drawdown / sharpe / win_rate / t_stat / p_value / n_samples | 数值 | 原始指标 |
| result_json | str | 六维得分 + 结论 + 诊断 JSON |
| data_version | str | `strategy-scoring-v1` |
| update_time | str | 生成时间 |

## 调用方式

```powershell
cd 开发产物
python scripts/test.py
python scripts/build.py
python scripts/validate_build.py
```

```python
from scripts.build import run
from scripts.strategy_score import score_strategy, format_report

# 单策略打分
res = score_strategy({...指标 dict...})
print(format_report(res))

# 多策略 → 生产 parquet
out = run([{...策略A...}, {...策略B...}], config={"write": True})
```

## Agent 执行规则

1. 优先读生产 `数据库.parquet` 的评分结果，不在查询时重复打分。
2. 用户没给指标时，主动询问 6 个最低必需项：年化收益、最大回撤、胜率、t值/p值、样本量、换手率。
3. 铁律：|t|<1.96 或 p>0.05 必点名「不显著」；成本必须扣；单段回测必标「无样本外」；估算指标必标注。
4. 评级 D（否决）是有效成果，不回避负向结论。

## 可被 Alpha 调用
- 是
- 调用限制：优先读生产 parquet；确需即时打分再调用 `score_strategy()`
- 依赖数据：上游回测指标

## 是否需要生产结果
- 是否生成 `数据库.parquet`：是（评估型）
- 更新频率：策略指标变化时重跑
- 字段结构：见上方输出表；详情见生产版 `SKILL.md`

## 验收要求
- 提供标准 `run(input_data, config=None)` 与 `validate_input`
- 输入异常必须明确报错
- `test.py` ≥20 项离线测试（实际 21 项）
- 反例识别：高收益但统计不显著的"假收益"策略必须被打低分

## 依赖
- Python 3.10+
- pandas / pyarrow（仅生产落盘用；评分核心纯标准库）

## 数据边界 / 免责

**已知限制**：① 断点阈值为经验值未标定；② 缺日频净值时回撤/夏普/波动只能估算；
③ 单段回测无法评估样本外。

> 仅量化研究与教育示例，**不构成投资建议**。
