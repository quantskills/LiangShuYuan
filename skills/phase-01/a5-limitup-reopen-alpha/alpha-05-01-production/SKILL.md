---
name: alpha-05-01-production
description: 当需要读取"炸板回封吃货比"因子（A0501）的生产计算结果时，使用此 skill。该 skill 只读取已生成的 Parquet 结果，不在调用时重新计算因子。
tags: [quant, alpha, production, stock]
---

# 炸板回封吃货比 生产结果（A0501）

## 适用场景
- 当用户需要查询 A0501 因子最新结果时
- 当交易 agent 需要使用该因子辅助交易判断时

## 结果文件
- **文件路径**：`数据库.parquet`（与本 SKILL.md 同目录，绝对路径 `D:\panda\.claude\skills\alpha-05-01-production\数据库.parquet`）
- **数据格式**：Parquet（pyarrow 引擎，列式压缩）
- **更新频率**：每日收盘后（T 日 15:30 之后由生产任务定时计算落盘）
- **生成方式**：由开发 skill `alpha-05-01` 的 `scripts/factor.py` 计算后写入；不接受手工修改

## 主键
联合主键（三者唯一）：
- `trade_date`
- `factor_id`（恒为 `"A0501"`）
- `ts_code`

## 字段说明
| 字段 | 类型 | 说明 |
|---|---|---|
| `trade_date` | string (YYYY-MM-DD) | 交易日期 |
| `asset_type` | string | 恒为 `"stock"` |
| `ts_code` | string | A 股股票代码（如 `000001.SZ`） |
| `factor_id` | string | 恒为 `"A0501"` |
| `factor_name` | string | 恒为 `"炸板回封吃货比"` |
| `factor_value` | float | 回封后尾段成交额 / 当日总成交额，∈ (0, 1] |
| `score` | float | 当日横截面百分位 × 100，∈ [0, 100] |
| `rank` | int | 当日横截面排名（1 为最强；method="min"，并列同名） |
| `signal` | string | `"buy"` (score ≥ 70 分位) / `"hold"`（其余） |
| `confidence` | float | `score / 100`，∈ [0, 1] |
| `data_version` | string | 数据版本，当前为 `"real-v1"` |
| `update_time` | string (ISO8601) | 因子计算时间戳 |

## 读取规则
```python
import pandas as pd
df = pd.read_parquet("D:/panda/.claude/skills/alpha-05-01-production/数据库.parquet")
# 默认使用最新有效交易日
latest = df["trade_date"].max()
today_signals = df[(df["trade_date"] == latest) & (df["signal"] == "buy")]
```

- **优先使用最新有效交易日**（`trade_date` 最大值）
- 若最新交易日没有数据（如当日全市场无炸板回封股票），可回退最近一个有数据的交易日，**但必须在下游日志中明示数据日期**
- **行集只包含当日炸板回封股票**——非入选股票不在表中、`factor_value` 也不会填 0
- **每天的样本数不固定**（取决于当日炸板回封股票数，通常 30–80 只）

## 信号语义
- `signal == "buy"`：当日 score 在前 30%（即 ≥ 70 分位），属于"被动吃单+大资金吸筹"信号最强的炸板回封股票，建议作为次日候选标的之一
- `signal == "hold"`：入选了炸板回封池但回封强度未到前 30%，**不**作为买入候选
- 信号有效期：T 日产出，对 T+1 日的开仓决策有效；T+2 起信号过期，需读取新一日数据

## 禁止行为
- **不允许**在 agent 调用时重新拉取原始行情
- **不允许**在 agent 调用时重新计算因子
- **不允许**手工修改 Parquet 结果
- **不允许**绕过本 skill 直接拼接其他来源的因子值

## 关联资源
- 开发 skill：[`alpha-05-01`](../alpha-05-01/SKILL.md)
- 数据口径与停牌处理：[`alpha-05-01/references/data_guide.md`](../alpha-05-01/references/data_guide.md)
