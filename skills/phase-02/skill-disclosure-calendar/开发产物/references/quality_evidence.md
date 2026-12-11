# 质量证据 · skill-disclosure-calendar

> 本文件记录：参数口径、**口径陷阱与假阳性**、真机样本量、修正前后对比、回归覆盖。  
> 数字均来自本机 `生产产物/数据库.parquet`（可复现）。**非投资建议。**

## 一、参数与状态机

| 规则 | 口径 |
|---|---|
| `delay_days` | `actual_disclosure_date - expected_disclosure_date`（自然日） |
| `on_time` | delay_days ≤ 0 且改期次数 = 0 |
| `delayed` | delay_days > 0 |
| `rescheduled` | delay_days ≤ 0 但存在 1–3 次披露日变更 |
| `unknown` | 预期/实际日期缺失 |
| `within_range` / `outside_range` | **业绩预告**双侧闭区间或单边 ±10% |
| `plan_within` / `plan_deviation` | **经营计划**类预告专用，不得标 outside_range |
| `result_value=attention` | 延期披露 **或** earnings `outside_range` |
| `result_value=watch` | 仅改期 **或** 仅 `plan_deviation`（未延期） |
| `result_value=normal` | 其余 |
| `DATA_VERSION` | **`disclosure-calendar-v2`** |

窗口默认：`20250101–20250630`。

## 二、真机生产结果（v2，可复现）

| 指标 | 数值 |
|---|---|
| 记录数 | **8090** |
| 股票数 | **5163** |
| 主键 `target_id` 唯一 | ✅ |
| 数据版本 | `disclosure-calendar-v2` |

### 披露状态分布

| 状态 | 条数 | 占比 |
|---|---:|---:|
| 准时 `on_time` | 7190 | 88.9% |
| 延期 `delayed` | 523 | 6.5% |
| 改期 `rescheduled` | 362 | 4.5% |
| 未知 `unknown` | 15 | 0.2% |

### 预告一致性分布（v2）

| 状态 | 条数 | 说明 |
|---|---:|---|
| `no_forecast_no_performance` | 7677 | 窗内多数报告期尚无预告/快报对齐 |
| `forecast_only` | 301 | 仅有业绩预告 |
| `performance_only` | 109 | 仅有业绩快报 |
| `within_range` | 2 | earnings 预告双齐且落入区间 |
| `plan_deviation` | **1** | 经营计划偏离（古井贡酒） |
| `outside_range` | **0** | v2 后 earnings 偏离（本窗无独立样本） |

同时具备预告+快报：**3** 条 —— 数据稀疏性的真实观察。

### 综合结论（v2 修正后）

| 结论 | 条数 | v1 → v2 变化 |
|---|---:|---|
| normal | 7204 | — |
| attention | **523** | −1（古井贡酒移出） |
| watch | **363** | +1（古井贡酒归入观察） |

---

## 三、口径陷阱与修正记录

### ✅ 陷阱 1【经营计划误报】plan 偏离 ≠ earnings outside_range

- **现象**：`forecast_type=经营计划` 时，上下限是**年度经营目标**而非法定业绩预告区间。
  按 earnings 口径标 `outside_range` 会触发 `attention`，误报为「预告暴雷」。
- **真机复现**：古井贡酒 `000596.SZ` @20241231

  | 字段 | 值 |
  |---|---|
  | 披露状态 | on_time |
  | 预告类型 | 经营计划 |
  | 预告上下限 | 7,950,000,000 / 7,950,000,000 |
  | 快报归母净利 | 5,513,917,926.63 |
  | **v1** | `outside_range` + **attention** |
  | **v2** | **`plan_deviation` + watch** |

- **修复**：`consistency_status(..., forecast_type)` 含经营计划时映射 `plan_within` / `plan_deviation`；
  `result_value` 规则：仅 `plan_deviation` 且未延期 → `watch`。
- **生产 patch**：`python build.py --patch-parquet` 就地修正 **1** 条（000596.SZ）。
- **回归**：`test_plan_not_earnings_outside`、`test_plan_deviation_is_watch_not_attention`、`test_patch_production_synthetic`。

### ✅ 陷阱 2【单边预告】±10% 带曾成死代码

- **现象**：旧逻辑在缺一侧上下限时把另一侧同时赋给 lo/hi，±10% 分支永不执行。
- **修复**：双侧齐全走闭区间；仅 floor 或 ceiling 时走 ±10% 容忍带。
- **回归**：`test_consistency_single_bound_band`、`test_consistency_earnings_range`。

### ✅ 陷阱 3【同报告期多条】须保留最新 info_date

- **现象**：同一 `(symbol, end_date)` 可能有多条预告或快报公告。
- **修复**：按 `info_date` 排序 `drop_duplicates(..., keep='last')`。
- **回归**：`test_dedupe_forecast_keeps_latest`、`test_dedupe_performance_keeps_latest`。

---

## 四、边界案例（真机）

### 1. 区间内但延期 · 红日药业 `300026.SZ` @20241231

延期 28 日 + within_range → **attention**（因延期，非偏离）。

### 2. 准时且区间内 · 迦南科技 `300412.SZ` @20241231

预告 3400 万–4400 万，实际 36,172,553.71 → within_range + normal。

### 3. 极端延期 Top

| 代码 | 简称 | 报告期 | 延期天数 |
|---|---|---|---:|
| 300225.SZ | 金力泰 | 20241231 | 68 |
| 600777.SH | ST新潮 | 20250331 | 66 |
| 002629.SZ | 仁智股份 | 20241231 | 52 |

---

## 五、已知限制

1. 预告/快报无日期窗参数，实现为全量拉取后按 symbol 过滤。
2. 双齐样本极少，一致性审计更适合个案复核。
3. 延期按自然日，不含交易日调整。
4. 经营计划语义因公司而异，本 skill 仅做类型分流，不解读计划合理性。

---

## 六、回归覆盖

`scripts/test.py`：**24** 项离线用例（含 validate、状态矩阵、earnings/plan 口径、dedupe、schema、render、patch、生产 parquet）。

生产验收：`python validate_build.py` → `rows=8090 symbols=5163 attention=523`。
