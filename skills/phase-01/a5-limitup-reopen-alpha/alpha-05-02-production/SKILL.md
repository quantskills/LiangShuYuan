---
name: alpha-05-02-production
description: 当需要读取"炸板回封速度"因子（A0502）的生产计算结果时，使用此 skill。该 skill 只读取已生成的 Parquet 结果，不在调用时重新计算因子。
tags: [quant, alpha, production, stock]
---

# 炸板回封速度 生产结果（A0502）

## 适用场景
- 当用户需要查询 A0502 因子最新结果时
- 当交易 agent 需要使用该因子辅助交易判断时

## 结果文件
- **文件路径**：`数据库.parquet`（与本 SKILL.md 同目录，绝对路径 `D:\panda\.claude\skills\alpha-05-02-production\数据库.parquet`）
- **数据格式**：Parquet（pyarrow 引擎，列式压缩）
- **更新频率**：每日收盘后（T 日 15:30 之后由生产任务定时计算落盘）
- **生成方式**：由开发 skill `alpha-05-02` 的 `scripts/factor.py` 计算后写入；不接受手工修改

## 主键
联合主键（三者唯一）：
- `trade_date`
- `factor_id`（恒为 `"A0502"`）
- `ts_code`

## 字段说明
| 字段 | 类型 | 说明 |
|---|---|---|
| `trade_date` | string (YYYY-MM-DD) | 交易日期 |
| `asset_type` | string | 恒为 `"stock"` |
| `ts_code` | string | A 股股票代码 |
| `factor_id` | string | 恒为 `"A0502"` |
| `factor_name` | string | 恒为 `"炸板回封速度"` |
| `factor_value` | float | `1 / break_bars`，∈ (0, 1]；越大表示开板时间越短，回封越快 |
| `score` | float | 当日横截面百分位 × 100，∈ [0, 100] |
| `rank` | int | 当日横截面排名（method="min"，并列同名） |
| `signal` | string | `"buy"` (score ≥ 70 分位) / `"hold"` |
| `confidence` | float | `score / 100`，∈ [0, 1] |
| `data_version` | string | 数据版本，当前为 `"real-v1"` |
| `update_time` | string (ISO8601) | 因子计算时间戳 |

## 读取规则
```python
import pandas as pd
df = pd.read_parquet("D:/panda/.claude/skills/alpha-05-02-production/数据库.parquet")
latest = df["trade_date"].max()
today_signals = df[(df["trade_date"] == latest) & (df["signal"] == "buy")]
```

- **优先使用最新有效交易日**
- 若最新交易日没有数据，可回退最近一个有数据的交易日，但必须在下游日志中明示数据日期
- 行集只包含当日炸板回封股票
- 每天的样本数不固定

## 信号语义
- `signal == "buy"`：当日 score 在前 30%，属于"开板时间短、买盘强势"的炸板回封股票
- `signal == "hold"`：入选了炸板回封池但回封速度未到前 30%
- 信号有效期：T 日产出，对 T+1 日的开仓决策有效

## 与 A0501 的关系
A0501（吃货比）与 A0502（速度）是同一份炸板回封股票池的**两个维度**：
- 同一交易日两个 parquet 中的 `ts_code` 集合**完全一致**
- 实盘可单用其一，也可加权合成（建议 0.6 × A0501 + 0.4 × A0502，回测中 A0501 的横截面区分度更强）

## 禁止行为
- **不允许**在 agent 调用时重新拉取原始行情
- **不允许**在 agent 调用时重新计算因子
- **不允许**手工修改 Parquet 结果

## 关联资源
- 开发 skill：[`alpha-05-02`](../alpha-05-02/SKILL.md)
- 数据口径与停牌处理：[`alpha-05-02/references/data_guide.md`](../alpha-05-02/references/data_guide.md)
