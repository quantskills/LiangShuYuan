---
name: alpha-05-02
description: 当需要开发、计算、验证"炸板回封速度"因子时，使用此 skill。覆盖数据获取、因子计算、未来函数检测、回测评估和信号输出。
tags: [quant, alpha, development, stock]
---

# 炸板回封速度 Alpha（A0502）

## 适用场景
- 当用户需要计算炸板回封速度因子时
- 当用户需要验证该因子是否有效（未来函数 / 字段契约 / 输入校验）时
- 当用户需要生成候选交易信号（每日 buy/hold 名单）时

## 因子逻辑
- **核心假设**：当日涨停且经历过"炸板 → 回封维持到收盘"的股票，若开板时间越短（回封越快），说明买盘力量越强，次日动量越强。
- **计算公式**：
  1. 当日 `close ≈ limit_up`（容差 1e-3）→ 进入涨停板股票池
  2. 在 1min 分钟线上识别"最后涨停点 i"（同 A0501）
  3. 令 `j = max{ k | k < i 且 bar[k] 涨停 }`，即最近一次封板下标
  4. `break_bars = i - j`（单位：1min K 线根数）
  5. `factor_value = 1 / break_bars`（取倒数让方向一致：越大越强）
- **排序方向**：升序，值越大越强（高分组买入）
- **适用市场**：A 股股票

## 输入数据
因子计算必须使用 PandaAI data 数据拉取库：

| 字段 | 说明 | 来源接口 |
|---|---|---|
| `trade_date` | 交易日期（YYYY-MM-DD） | `panda_data.get_stock_daily` |
| `ts_code` | 股票代码 | `panda_data.get_trade_list` |
| `close` | 当日收盘价 / 分钟收盘价 | `get_stock_daily` / `get_stock_min` |
| `limit_up` | 当日涨停价 | `get_stock_daily` |
| `amount` | 日成交额 / 分钟成交额 | `get_stock_daily` / `get_stock_min` |
| `datetime` | 分钟线时间戳 | `get_stock_min`（frequency="1m"） |

详细字段口径与停牌处理见 [`references/data_guide.md`](references/data_guide.md)。

## 输出结果
12 列横截面因子表（`pd.DataFrame`），与 Alpha 工厂规范 §9 一致：

| 字段 | 说明 |
|---|---|
| `trade_date` | 交易日期 |
| `asset_type` | 固定 `"stock"` |
| `ts_code` | 股票代码 |
| `factor_id` | 固定 `"A0502"` |
| `factor_name` | 固定 `"炸板回封速度"` |
| `factor_value` | `1 / break_bars` ∈ (0, 1] |
| `score` | 当日横截面百分位 × 100 ∈ [0, 100] |
| `rank` | 当日横截面排名（method="min"） |
| `signal` | `"buy"` (score ≥ 70) / `"hold"` |
| `confidence` | `score / 100` |
| `data_version` | `"real-v1"` |
| `update_time` | 计算时间 ISO8601 |

## 使用方式
```bash
cd .claude/skills/alpha-05-02

# 单日计算因子（默认日期由 PANDA_DATA_TRADE_DATE 环境变量控制）
python scripts/factor.py

# 离线 / 合成数据自检
python scripts/validate.py

# 多日回测（默认 5 天窗口，含样本外切分）
python scripts/backtest.py
```

需先在项目根 `D:\panda\.env` 配置：
```
PANDA_DATA_USERNAME=...
PANDA_DATA_PASSWORD=...
```

## 验收要求
- 不允许未来函数
- 必须有样本外验证（`backtest.py` 含 7:3 时序切分）
- 必须有回测指标（IC / ICIR / Rank IC / 分层收益 / MDD / 换手率 / OOS IC）
- 必须使用 PandaAI data 数据拉取库
- 不通过 `validate.py` 不得进入生产
