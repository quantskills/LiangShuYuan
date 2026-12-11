---
name: alpha-A8
description: 当需要开发、计算、验证「短期反转」因子时使用此 skill。方向：短期反转（反向因子，收盘决策），H=5，买入低开/超跌、卖出高开/涨多。
tags: [quant, alpha, development, stock]
---

# 短期反转 Alpha

## 适用场景
- 当用户需要计算短期反转（均值回归）信号时
- 当用户需要识别高开回落/低开反弹的交易机会时

## 因子逻辑
- **核心假设**：A 股短期反转主导——近期涨幅大且隔夜高开的个股后续大概率回落（卖），近期跌幅大且隔夜低开的个股后续倾向于反弹（买）。
- **决策口径**：主导项 ret_5d 需当日 close、score 亦在收盘后确定，属**收盘决策因子**（次日执行），并非可在集合竞价用 gap 直接下单的隔夜信号。
- **计算公式**：
  1. 隔夜高开 gap = open_t / pre_close_t - 1（权重 0.5）
  2. 近期涨幅 ret_5d = close_t / close_{t-5} - 1（权重 1.0，信号主体）
  3. raw = 0.5×z(gap) + 1.0×z(ret_5d)
     factor_value = **-raw**（取负做反转）
  4. score = 横截面百分位 × 100
  5. signal = buy(score≥80)/sell(score≤20)/hold

  回测最佳权重调优：gap权重=0.5，ret_5d权重=1.0，持有期H=5

- **排序方向**：因子值越大越好（越大=低开+超跌→预期反弹），先取负再评分
- **适用市场**：A股全市场（剔除ST）

## 输入数据
| 接口 | 用途 |
|---|---|
| `panda_data.get_stock_daily` / `get_market_data` | 日K线（open, close, pre_close） |

| 字段 | 说明 | 来源 |
|---|---|---|
| trade_date | 交易日期 | 行情源 |
| ts_code | 股票代码 | 行情源 |
| open | 开盘价 | 日K线 |
| close | 收盘价 | 日K线 |
| pre_close | 前收盘价 | 日K线（数据源直供） |

## 输出结果
| 字段 | 说明 |
|---|---|
| factor_value | 负号后的合成值（越大=买入信号越强） |
| score | 标准化评分 0-100 |
| signal | buy(score≥80)→反转买入 / sell(score≤20)→反转卖出 |

## 使用方式
```bash
python scripts/factor.py
python scripts/validate.py
python scripts/backtest.py
```

## 验收要求
- 不允许未来函数：validate 第一层做**截断重算不变性检测**（截断后重算 factor_value 与原值逐元素比对）+ shift 方向断言，非硬编码 pass
- Rank IC ≥ 0.02（H=5，设计口径为**正向 IC**；反转符号写反将判未达标）
- 样本外：**多数年份 IC 同向（正）且显著（|t|≥2）**，非"任一年 |IC|>0.01"
