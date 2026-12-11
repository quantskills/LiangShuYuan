---
name: alpha-A7-production
description: 当需要读取「概念热度/行业过热反转」Alpha 的生产计算结果时，使用此 skill。该 skill 只读取已生成的 Parquet 结果，不在调用时重新计算因子。
tags: [quant, alpha, production, stock]
---

# 概念热度（行业过热反转）生产结果

## 适用场景
- 当用户需要查询行业热度因子最新结果时
- 当交易 agent 需要使用该因子辅助行业轮动/反转交易判断时

## 结果文件
- 文件路径：`alpha-A7/生产产物/数据库.parquet`
- 数据格式：Parquet
- 更新频率：每日收盘后（T日 15:30 后自动计算）
- 生成方式：生产任务定时调用 `factor.py` 计算并写入 Parquet

## 主键
- `trade_date` — 交易日期
- `factor_id` — 因子编号（A7）
- `ts_code` — 股票代码

## 因子方向
- **行业过热反转**（Rank IC = -0.0418, H=20）
- buy → 低热行业（score ≤ 20，行业热度最低的 20%）
- sell → 高热行业（score ≥ 80，行业热度最高的 20%）
- 因子值越小预期收益越高

## 字段说明
| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | date | 交易日期 |
| asset_type | string | 固定 'stock' |
| ts_code | string | 股票代码（如 000001.SZ） |
| factor_id | string | 因子编号，固定 'A7' |
| factor_name | string | 因子名称，固定 '概念热度' |
| industry_code | string | 申万一级行业代码 |
| industry_name | string | 申万一级行业名称 |
| factor_value | float | 行业热度分（同行业共享） |
| score | float | 标准化评分 0-100（越低越好） |
| rank | int | 横截面排名（从小到大） |
| signal | string | buy（score≤20）/ sell（score≥80）/ hold |
| confidence | float | 置信度（0-1） |
| data_version | string | 数据版本（YYYYMMDD_HHMMSS） |
| update_time | datetime | 结果生成时间（ISO 8601） |

## 读取规则
交易 agent 读取 `数据库.parquet`，优先使用最新有效交易日结果。

```python
import pandas as pd

# 读取生产结果
df = pd.read_parquet('alpha-A7/生产产物/数据库.parquet')

# 获取最新交易日数据
latest_date = df['trade_date'].max()
latest = df[df['trade_date'] == latest_date]

# 获取买入信号（低热反转）
buy_signals = latest[latest['signal'] == 'buy']

# 按评分升序（越低越好）
buy_signals.sort_values('score')
```

## 禁止行为
- 不允许在 agent 调用时重新拉取原始行情。
- 不允许在 agent 调用时重新计算因子。
- 不允许手工修改 Parquet 结果。
- 不允许绕过本 skill 直接调用开发脚本。

## 数据质量保障
- 每次生成前自动运行沙漏检测
- 主键唯一性检查（trade_date + ts_code + factor_id）
- 必须字段完整性检查
- 分值范围检查（score ∈ [0, 100]）
- 信号合法性检查（buy/sell/hold）
- 版本追溯（每次生成写入 data_version）
