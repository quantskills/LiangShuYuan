---
name: skill-lhb-seat-classifier
description: 当需要识别 A 股龙虎榜席位性质（机构 vs 著名游资 vs 北向 vs 量化）、判断"机构净买入还是知名游资净买入"、并回测"席位性质 → 未来收益"的策略有效性时，使用此 skill。支持从 PandaData 拉取龙虎榜席位明细、识别席位身份（含章盟主/炒股养家/佛山系等著名游资）、生成机构/游资净买信号，并落地 parquet + HTML 看板 + 策略回测报告。
tags: [quant, build, development, dragon-tiger, seat, strategy, backtest]
---

# 龙虎榜席位性质识别 + 策略回测

## 工具定位

- 工具类型：识别分析型 + 策略型 BUILD
- 解决问题：把龙虎榜原始席位明细，识别成「机构 / 著名游资 / 北向 / 量化 / 普通」五类资金画像，**重点回答"机构还是著名游资"**，并回测哪类席位净买入更能预示未来上涨
- 使用对象：盘后复盘 agent / 游资情绪 Alpha / 择时策略 / 人工复盘

## 数据现实（重要：已真机实测）

- 作业表接口 `get_lhb_detail`：全市场龙虎榜买卖席位明细。
  字段：`symbol / date / agency / b_value / s_value / rank / reason / side / type`。
- `get_lhb_list`：龙虎榜异动股列表（上榜原因/金额/涨跌幅/换手）。
- `get_stock_daily`：日线行情（open/high/low/close/pre_close/limit_up/limit_down），用于计算未来收益。
- ⚠️ `get_lhb_detail` 全市场**一次拉跨月会因响应过大断流**（IncompleteRead），须**按月分批**拉取（见 `run_production.py`）。

## 核心框架

```
PandaData 龙虎榜席位明细（get_lhb_detail 按月分批）
   ↓ ① validate_input：symbol/date/agency/b_value/s_value 必填
   ↓ ② seat_identify.match_seat：北向>机构>著名游资库>量化>普通
   ↓ ③ signal_logic.build_pool：个股级 机构/游资/北向/量化/总 净额聚合
   ↓ ④ 信号判断：机构净买 / 著名游资净买 / 机构+游资共振 / 无信号
   ↓ ⑤ backtest.run_backtest：未来 T+1/5/10/20 收益分组对比 + 超额 + IC（T+1 开盘价买入，消除涨停封板失真）
   ↓ ⑥ 生产 parquet + HTML 看板 + 回测报告
```

### 模块职责

| 模块 | 职责 |
|---|---|
| `datasource.py` | 凭证、`init_auth`、龙虎榜明细/列表/行情拉取（按月分批） |
| `seat_identify.py` | 席位身份库 + `match_seat`（机构 vs 著名游资 vs 北向 vs 量化） |
| `signal_logic.py` | `build_pool` 聚合、`to_standard_output` 标准化（纯逻辑零 IO） |
| `backtest.py` | 未来收益计算、分组对比、超额、IC（纯 pandas/numpy，无 scipy） |
| `render.py` | HTML 看板 + 回测报告（自包含，不依赖 CDN） |
| `build.py` | `run` / `validate_input` / CLI 入口 |
| `run_production.py` | 按月分批生产运行器 |

## 席位身份库（核心资产，`seat_identify.py`）

- 北向 / 机构：确定性关键词（`沪深股通专用` / `机构专用`），零歧义。
- 著名游资：`SEAT_LIBRARY` 种子库（~44 条），**含具体身份**：
  - S 级：中信溧阳路、华泰益田路荣超、中泰欢乐海岸、国盛宁波桑田路、华鑫宛平南路(炒股养家)、国君上海江苏路(章盟主)…
  - A 级：宁波解放南路、财通杭州上塘路、佛山系、成都系、银河绍兴…
  - B 级：东财拉萨系、温州帮、义乌帮…
- 量化：华鑫上海分公司、国君/中信总部通道。
- 外部覆盖：环境变量 `LHB_SEAT_OVERRIDE` 指向 JSON `[{"match","seat_name","tier","note"}]`，优先于内置库。
- ⚠️ 席位—游资对应会随时间变动，须持续核对；仅供研究参考，不构成指认或投资建议。

## 输入

席位明细（来自 PandaData `get_lhb_detail`，或调用方传入）：

| 字段 | 类型 | 必须 | 说明 |
|---|---|---|---|
| symbol | str | 是 | 股票代码 |
| date | str | 是 | 龙虎榜日期 |
| agency | str | 是 | 营业部名称（席位识别输入） |
| b_value / s_value | float | 是 | 买入 / 卖出金额 |
| rank / reason / side / type | - | 否 | 排名 / 原因 / 方向 / 类型 |

## 输出

标准化面板（BUILD §11 兼容）。主键 `(trade_date, build_id, target_id, result_type)`。

| 字段 | 说明 |
|---|---|
| trade_date / build_id / build_name | 日期 / `LHBS` / `lhb-seat-classifier` |
| target_id / symbol / name | 标的 |
| result_type | `lhb_stock`(个股) / `lhb_summary`(每日 1 行 MARKET 汇总) |
| inst_buy/inst_sell/inst_net | 机构 买/卖/净 |
| hotmoney_buy/hotmoney_sell/hotmoney_net | 著名游资 买/卖/净 |
| north_* / quant_* | 北向 / 量化 买/卖/净 |
| n_inst_seats / n_hotmoney_seats | 机构席位数 / 著名游资席位数 |
| top_hotmoney_seat / hotmoney_names | 领衔游资身份 / 全部游资身份列表 |
| is_inst_signal / is_hotmoney_signal / signal_type | 机构信号 / 游资信号 / 信号类型 |
| result_json | 全状态 JSON；MARKET 行存汇总 dict |

## 调用方式

```powershell
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"

cd 开发产物
python scripts/test.py                # 离线测试（24 项，全绿）
python scripts/run_production.py --start 20260101 --end 20260914   # 生产：拉数+识别+回测
```

```python
from scripts.build import run

# 调用方已有席位明细 → 只识别+聚合（不联网）
out = run(detail_df, config={"write": False, "do_backtest": False})

# 全流程（拉数+识别+回测+落盘）
out = run(None, config={"start_date": "20260914", "end_date": "20260914"})
```

## Agent 执行规则

1. 优先读生产 `数据库.parquet`，不在查询时重复全市场拉数。
2. 调用方已有席位明细 → `run(df, ...)` 跳过联网。
3. 回测结论须注明：席位标签来自可维护种子库，样本区间有限，不构成投资建议。
4. 「机构/著名游资」结论来自数据源 agency 名称 + 身份库匹配，不做二次研判。

## 可被 Alpha 调用

- 是
- 调用限制：输入须含 `symbol + agency + b_value + s_value`
- 依赖数据：龙虎榜席位明细 + 日线行情

## 是否需要生产结果

- 是否生成 `数据库.parquet`：是（结果型）
- 更新频率：每日收盘后 `run_production.py` 追加/重跑
- 额外产物：`sample_dashboard.html`（席位识别看板）+ `回测报告.html/.txt`（策略回测）

## 验收要求

- 提供标准 `run(input_data, config=None)` 与 `validate_input`
- 输入异常必须明确报错
- `test.py` ≥20 项离线测试（本 skill 24 项）
- 必须使用 PandaData 或调用方标准结构化数据
- 结果型必须交付可读的 `数据库.parquet`

## 依赖

- Python 3.10+
- panda_data ≥ 0.0.9（get_lhb_detail / get_lhb_list / get_stock_daily）
- pandas / numpy / pyarrow

## 数据边界 / 免责

**已知限制**：① 席位—游资对应随时间变动，身份库需持续维护；② 回测样本受龙虎榜历史深度限制；③ 龙虎榜仅异动日有数据，非全市场。

> 仅量化研究与教育示例，**不构成投资建议**。
