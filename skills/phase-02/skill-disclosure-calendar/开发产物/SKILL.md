---
name: skill-disclosure-calendar
description: 当需要检查定期报告披露日历、延期改期，或核对业绩预告/快报与实际一致性时使用此 skill。含经营计划口径陷阱处理。
tags: [quant, build, development, disclosure, earnings]
---

# 披露日历 & 预告一致性 BUILD

## 工具定位

- **工具类型**：结果型 BUILD（日历审计 + 预告一致性）
- **解决问题**：
  1. 哪些报告期**延期披露**、改期几次？
  2. 业绩预告/快报与**实际归母净利**是否一致？
  3. **经营计划**类预告偏离是否被误报成 earnings outside_range？
- **使用对象**：财报季复盘 agent / 合规监控 / 人工尽调
- **明确不做**：不预测股价、不给买卖建议。仅研究/教育示例。

## 核心框架

```
get_stock_disclosure_date（披露日历）
   ↓ delay_days / change_count → disclosure_status
get_fina_forecast + get_fina_performance
   ↓ 同 (symbol,end_date) 保留最新 info_date
   ↓ merge
   ↓ 一致性判定
       ├─ forecast_type 含「经营计划」→ plan_within / plan_deviation  ← 陷阱 1
       └─ 其余 earnings → within_range / outside_range（双侧闭区间 / 单边 ±10%）← 陷阱 2
   ↓ result_value：plan_deviation 且未延期 → watch（不是 attention）
   → calendar_audit 行 + HTML 看板
```

### 两大口径陷阱（本 skill 的核心价值）

**① 经营计划 ≠ 业绩预告**

`forecast_type` 含「经营计划」时，上下限是经营目标而非法定预告区间。
真机：古井贡酒 `000596.SZ` @20241231 —— 计划 79.5 亿 vs 实际 55.1 亿。

| 修正前 | 修正后 |
|---|---|
| `outside_range` + attention | `plan_deviation` + **watch** |

**② 单边预告 ±10% 带**

缺一侧上下限时，以该侧为中心 ±10%；双侧齐全走闭区间 `[floor, ceiling]`。

## 模块结构

| 文件 | 职责 |
|---|---|
| `calendar_logic.py` | 纯逻辑：disclosure_status、consistency_status、assemble、summarize |
| `datasource.py` | PandaData 拉数 |
| `build.py` | `run` / `validate_input` / `patch_production_parquet` / CLI |
| `render.py` | HTML 看板 |
| `test.py` | 24 项离线回归 |
| `validate_build.py` | 生产 parquet 枚举验收 |

## 输出字段（主键）

主键 `(trade_date, build_id="DISC", target_id, result_type)`，`target_id = symbol::end_date`。

| 字段 | 说明 |
|---|---|
| `disclosure_status` | on_time / delayed / rescheduled / unknown |
| `consistency_status` | earnings: within_range, outside_range；计划: plan_within, plan_deviation；稀疏态等 |
| `forecast_type` | 预告类型（含「经营计划」触发 plan 口径） |
| `result_value` | normal / watch / attention |
| `delay_days` | 实际 − 预期（自然日） |
| `data_version` | `disclosure-calendar-v2` |

## 输入

`run(input_data, config=None)`：

| 形态 | 例 |
|---|---|
| 在线 | `{"start_date":"20250101","end_date":"20250630","symbols":null}` |
| 离线 | `config={"frames": {"disclosure":..., "forecast":..., "performance":...}, "write": False}` |

`validate_input` 要求 `start_date` / `end_date` 为 8 位 YYYYMMDD。

## 调用方式

```powershell
cd 开发产物/scripts
python test.py
python build.py --start 20250101 --end 20250630
python build.py --patch-parquet    # 修正已有 parquet 经营计划口径
python validate_build.py
```

```python
from build import run, patch_production_parquet
res = run({"start_date": "20250101", "end_date": "20250630"}, config={"write": True})
patch_production_parquet()  # v1 → v2 就地修正
```

## 综合结论规则

| 条件 | result_value |
|---|---|
| `disclosure_status=delayed` | attention |
| `consistency_status=outside_range` | attention |
| `consistency_status=plan_deviation`（且未延期） | **watch** |
| `disclosure_status=rescheduled` | watch |
| 其余 | normal |

## 凭证

`PANDA_DATA_USERNAME` / `PANDA_DATA_PASSWORD`（或 `PANDA_USERNAME` / `PANDA_PASSWORD`），**绝不硬编码**。

## 回归

24 项离线测试，覆盖 validate、状态矩阵、earnings/plan 口径、dedupe、schema、render、patch。
详见 `references/quality_evidence.md`。
