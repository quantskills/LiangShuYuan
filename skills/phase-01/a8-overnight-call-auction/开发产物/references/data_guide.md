# Alpha-A8 数据指南

## 1. 数据源
panda_data v0.0.9。认证同 alpha-A7（.env 文件）。

## 2. 数据接口
| 接口 | 用途 |
|---|---|
| `panda_data.get_stock_daily(...)` | 日K线 |
| 或 `panda_data.get_market_data(type='stock')` | 同上 |

参数：`st=False`（剔除ST）

## 3. 数据字段
| 原始字段 | 映射 | 来源 |
|---|---|---|
| symbol | ts_code | 行情 |
| date | trade_date | 行情 |
| open | open | 日K线 |
| close | close | 日K线 |
| pre_close | pre_close | 日K线（数据源直供） |

## 4. 因子设计说明

### 连续代理 vs 事件硬阈值
题面"昨日涨停 + 今日开盘涨幅 3%~7%"是事件硬阈值，符合条件的票太少（IC不稳定），
故用连续代理：

| 分项 | 原始 | 标准化 | 权重 |
|---|---|---|---|
| gap = open/pre_close - 1 | 隔夜高开幅度 | z-score | **0.5** |
| ret_5d = close/close.shift(5) - 1 | 近5日涨幅 | z-score | **1.0**（信号主体） |

权重经回测调优（H=5）：Rank IC=0.0022(原始)→0.0181(取负+5d)→**0.0287(调权重)**。

### 进阶事件版
如需验证事件版：
```python
mask = (昨涨幅 ≥ 0.098) & (今开涨幅 ∈ [0.03, 0.07])
```
仅保留满足条件的标的，其余 signal='hold'。

## 5. 缺失/停牌处理
- `trade_status != 0` → 剔除
- `close <= 0` 或缺失 → 剔除
- `pre_close` 缺失 → 剔除

## 6. 版本追溯
- data_version = YYYYMMDD_HHMMSS
- update_time = ISO 8601
