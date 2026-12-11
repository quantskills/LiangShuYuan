---
name: skill-lhb-seat-classifier-production
description: 当需要读取龙虎榜席位性质识别（机构 vs 著名游资）+ 策略回测的生产结果时，使用此 skill。读取已生成的 Parquet 席位识别结果、机构/游资净买信号与策略回测报告，不重复抓取与重算。
tags: [quant, build, production, dragon-tiger, seat, strategy]
---

# 龙虎榜席位性质识别 + 策略回测 生产结果（LHBS）

## 工具定位

- 工具类型：结果型 BUILD
- 服务对象：盘后复盘 agent / 游资情绪 Alpha / 择时策略 / 人工复盘
- 是否可被 Alpha 调用：是

## 回测结论（重要：读取方须知）

龙虎榜"跟榜买票"是**追高陷阱**：T+1 微弱正收益（+0.38%~+0.55%）扣成本后归零，T+5 起显著亏损（T+20 平均 -3.7%~-3.9%）。席位性质（机构 vs 游资）对短线收益区分度极弱。本结果用于**复盘 / 情绪监控 / 避坑**，**不构成"跟着买"的交易信号**。

## 结果文件

- 文件路径：`数据库.parquet`
- 数据格式：Parquet
- 更新频率：每日收盘后，由开发产物 `run_production.py` 生成
- 生成任务：`python 开发产物/scripts/run_production.py --start <起> --end <止>`

## 主键

- `trade_date` / `build_id` / `target_id` / `result_type`

## 字段说明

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
| data_version / update_time | 版本 / 生成时间 |

## 读取规则

```python
import pandas as pd, json
df = pd.read_parquet("skill-lhb-seat-classifier/生产产物/database.parquet")
stocks = df[df["result_type"] == "lhb_stock"]
# 机构净买榜
stocks[stocks["is_inst_signal"]].sort_values("inst_net", ascending=False)
# 著名游资净买榜
stocks[stocks["is_hotmoney_signal"]].sort_values("hotmoney_net", ascending=False)
# 机构+游资共振
stocks[stocks["signal_type"] == "机构+游资共振"]
# 某游资身份今天买了哪些：解析 result_json.hotmoney_names 按 seat_name 过滤
```

agent 按 `result_type` 先拆个股/汇总，再按 `signal_type`/`inst_net`/`hotmoney_net` 查询。
展示可调用开发产物 `render.render_html` / `render.render_backtest_html`。
回答需注明席位标签来自可维护种子库，应结合实际席位核对。

## 禁止行为

- 不允许多人查询时重复触发重抓取/重算（重算走开发产物 `run_production`）。
- 不允许手工修改 Parquet 结果。
- 生产结果异常时必须提示数据日期和异常原因（如某月拉取失败、当日无龙虎榜）。
