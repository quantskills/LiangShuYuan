---
name: alpha-A7
description: 当需要开发、计算、验证「概念热度」因子（申万一级行业热度）时使用此 skill。支持数据获取、因子计算、沙漏检测、回测评估和信号输出。
tags: [quant, alpha, development, stock]
---

# 概念热度 Alpha（行业过热反转）

## 适用场景
- 当用户需要计算申万一级行业热度因子时
- 当用户需要识别过热/过冷行业并生成反转交易信号时
- 当用户需要板块轮动视角的 Alpha 信号时

## 因子逻辑
- **核心假设**：A 股存在行业过热反转效应——短期被追捧的高热行业（动量强、资金涌入、广度扩散）后续回调概率大，而受冷落的低热行业后续有超额收益。回测确认：Rank IC = **-0.0418**（H=20），方向为**反向**。
- **计算公式**：
  1. 每只股票计算 20日动量（close - close_20d / close_20d），20日均线（close > MA_20d）
  2. 按申万一级行业聚合：
     - 动量 = 行业内个股 20日收益率的等权均值
     - 资金流 = (行业当日总成交额 / 过去20日均值) - 1
     - 广度 = 行业内收盘价站上 20 日均线的个股占比
  3. 三项在同一交易日、跨行业做 z-score 标准化后取均值 → 行业热度分
  4. 每只股票的 factor_value = 其所属行业的热度分
  5. score = 全市场横截面百分位排名 × 100
  6. signal：score ≤ 20 → buy（低热反转买入）、score ≥ 80 → sell（高热反转卖出）

- **排序方向**：从小到大（因子值越小 → 行业越冷 → 预期收益越高）
- **适用市场**：A股全市场（剔除ST）
- **默认持有期**：H=20 日（|IC|=0.0418 最大）

## 输入数据
因子计算使用 panda_data 数据拉取库：

| 接口 | 用途 |
|---|---|
| `panda_data.get_market_data(type='stock')` | 日频行情（close, volume, amount） |
| `panda_data.get_industry_constituents()` | 申万一级行业历史成分（in_date/out_date） |

| 字段 | 说明 | 来源 |
|---|---|---|
| trade_date | 交易日期 | 行情/交易日历 |
| ts_code | 股票代码 | 行情源 |
| close | 收盘价 | 日频行情 |
| volume | 成交量 | 日频行情 |
| amount | 成交额 | 日频行情 |
| industry_name | 申万一级行业名称 | 行业成分 |

## 输出结果
| 字段 | 说明 |
|---|---|
| factor_value | 行业热度分（同行业股票共享） |
| score | 标准化评分（0-100），越低越好（反向信号） |
| signal | 交易信号：buy（score≤20）/ sell（score≥80）/ hold |
| forward_return_5d/10d/20d | 多持有期未来收益（回测用） |

## 使用方式
```bash
cd 开发产物/scripts
python factor.py                                    # 默认 2023-01-01 ~ 今天
python factor.py --start 20230101 --end 20260617    # 指定日期
python validate.py                                   # 三层沙漏验证
python backtest.py                                   # 回测评估
```

## 验收要求
- 不允许未来函数：validate 第一层做**截断重算不变性检测**（截断到中点后 factor_value 与原值逐元素比对）+ PIT 说明，非硬编码 pass
- 样本外：**多数年份 IC 同向（反转=负）且显著（|IC|≥0.02 且 |t|≥2）**，非"任一年 |IC|>0.01"
- 回测终判：观测 IC 需与部署方向一致（负）且 |IC|≥0.02，方向相反即判未达标
- 必须使用 panda_data 实现；依赖见 `requirements.txt`，凭证见 `.env.example`
- 不通过验证不得进入生产
