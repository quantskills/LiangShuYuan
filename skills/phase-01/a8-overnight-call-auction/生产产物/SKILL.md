---
name: alpha-A8-production
description: 当需要读取「短期反转」Alpha 生产计算结果时使用此 skill。只读 Parquet，不重算。
tags: [quant, alpha, production, stock]
---

# 短期反转生产结果

## 适用场景
- 查询短期反转因子最新结果
- 交易 agent 辅助短期反转信号判断

## 方向
- **短期反转**（收盘决策，次日执行；Rank IC=+0.0287，H=5）
- buy → score≥80：低开+近期超跌，预期反弹买入
- sell → score≤20：高开+近期涨多，预期回落卖出

## 结果文件
- 路径：`alpha-A8/生产产物/数据库.parquet`
- 格式：Parquet，每日收盘后更新

## 主键
trade_date + factor_id + ts_code

## 字段说明
| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | date | 交易日期 |
| asset_type | string | stock |
| ts_code | string | 股票代码 |
| factor_id | string | A8 |
| factor_name | string | 短期反转 |
| factor_value | float | 反转合成值（越大=超跌越深） |
| score | float | 0-100 |
| rank | int | 横截面排名 |
| signal | string | buy/sell/hold（反转方向） |
| gap | float | 隔夜高开原始值 |
| ret_5d | float | 近5日涨幅原始值 |
| confidence | float | 置信度 |
| data_version | string | 版本号 |
| update_time | datetime | 更新时间 |

## 禁止行为
- 不允许在 agent 调用时重拉行情
- 不允许重算因子
- 不允许手工修改 Parquet
