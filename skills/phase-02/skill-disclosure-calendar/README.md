# 📅 披露日历 & 预告一致性

**简体中文** | [English](README.en.md)

> 对齐 A 股**定期报告披露日历**（预期/实际/改期）与**业绩预告/快报**，输出延期、改期次数与预告一致性审计。
> **口径：按 `(symbol, end_date)` 对齐，非实时披露播报。**

> 项目状态：QUANTSKILLS **社区项目（Community Project）**，未经官方审核 / 认证 / 背书。

<p align="center">
  <img alt="type" src="https://img.shields.io/badge/type-BUILD%20skill-brightgreen">
  <img alt="version" src="https://img.shields.io/badge/data-disclosure--calendar--v2-informational">
  <img alt="tests" src="https://img.shields.io/badge/offline%20tests-24%20passing-success">
  <img alt="records" src="https://img.shields.io/badge/生产样本-8090%20行-orange">
  <img alt="data" src="https://img.shields.io/badge/data-PandaData-ff69b4">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-lightgrey">
</p>

---

## 📖 这是什么

上市公司必须在交易所预约并按期披露定期报告。若**实际披露日晚于预期**、或**多次改期**，往往是流程异常或信息风险的早期信号。

同时，许多公司在披露前会发布**业绩预告**或**业绩快报**。本 skill 把「预告区间」与「快报/实际归母净利」对齐，回答：

| 问题 | 输出 |
|---|---|
| 是否延期披露？ | `disclosure_status=delayed` + `delay_days` |
| 是否改期但未延期？ | `disclosure_status=rescheduled` |
| 预告与实际是否一致？ | `consistency_status`（含 earnings 区间 / 经营计划口径） |
| 综合要不要盯？ | `result_value`：`normal` / `watch` / `attention` |

---

## 🧭 处理流水线

```mermaid
flowchart TD
    A["📊 get_stock_disclosure_date<br/>披露日历（预期/实际/改期）"] --> B["按 symbol 过滤"]
    C["get_fina_forecast<br/>业绩预告"] --> D["同 (symbol,end_date)<br/>保留最新 info_date"]
    E["get_fina_performance<br/>业绩快报"] --> D
    B --> F["merge on (symbol, end_date)"]
    D --> F
    F --> G{"forecast_type 含<br/>「经营计划」？"}
    G -->|"否"| H["earnings 口径<br/>within_range / outside_range"]
    G -->|"是"| I["plan_within / plan_deviation<br/>≠ outside_range"]
    H --> J["综合结论 result_value"]
    I --> J
    J --> K["database.parquet + HTML 看板"]
```

---

## ⚠️ 两个必须知道的口径陷阱

这两项是本 skill 相对「简单日期差分」的核心价值。

### ① 经营计划 ≠ 业绩预告上下限

`forecast_type` 含 **「经营计划」** 时，上下限往往是**年度经营目标**而非法定业绩预告区间。
若仍标 `outside_range` 并升 `attention`，会把**计划偏离**误报成**预告暴雷**。

| 案例 | 预告类型 | 计划值 | 快报归母净利 | 修正前 | 修正后 |
|---|---|---:|---:|---|---|
| 古井贡酒 `000596.SZ` @20241231 | 经营计划 | 79.5 亿（单点） | 55.14 亿 | `outside_range` + **attention** | **`plan_deviation` + watch** |

**规则**：

- 经营计划 + 区间内 → `plan_within`
- 经营计划 + 区间外 → `plan_deviation`
- **仅** `plan_deviation` 且未延期 → `watch`（观察），**不是** `attention`

### ② 单边预告 ±10% 带（双侧走闭区间）

缺一侧上下限时，旧实现曾把另一侧同时赋给 lo/hi，±10% 分支成死代码。

| 场景 | 判定 |
|---|---|
| 上下限齐全 | 闭区间 `[floor, ceiling]`（颠倒自动交换） |
| 仅 floor 或仅 ceiling | 以该侧为中心 **±10%** 容忍带 |
| 双侧同值单点（如经营计划 79.5 亿） | 仍按精确点比较，偏离即 plan_deviation |

---

## 🚀 快速开始

```powershell
pip install --upgrade panda_data pyarrow pandas
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"

cd 开发产物\scripts
python test.py                              # 全离线 24 用例
python build.py --start 20250101 --end 20250630   # 拉数 + 落盘 + HTML
python build.py --patch-parquet             # 就地修正已有 parquet 经营计划口径
python validate_build.py                    # 生产 schema 验收
```

离线开发（无需联网）：

```python
from build import run
run({"start_date": "20250101", "end_date": "20250630"},
    config={"write": False, "frames": {...}})
```

---

## 📂 目录

```
开发产物/
  scripts/
    calendar_logic.py  核心逻辑（披露状态 + 一致性 + 经营计划陷阱 + assemble）
    datasource.py      PandaData 拉数
    build.py           run / validate_input / patch_parquet / CLI
    render.py          暗色 HTML 看板
    test.py            全离线合成夹具（24 用例）
    validate_build.py  生产 parquet 枚举验收
  references/
    api_guide.md
    quality_evidence.md  假阳性/口径陷阱 + 真机数字 + 修正前后
  SKILL.md / skill.json
生产产物/
  数据库.parquet           8090 行 / 5163 只（20250101–20250630 窗）
  sample_dashboard.html    看板样本
  SKILL.md
```

---

## ⚖️ 数据与免责

**数据源**：PandaData `get_stock_disclosure_date`、`get_fina_forecast`、`get_fina_performance`（凭证走环境变量，**绝不硬编码**）。

**已知限制**：

1. 预告/快报接口无日期窗 —— 全量拉取后按披露 symbol 过滤，对齐键是 `(symbol, end_date)`。
2. 同时有预告+快报的样本极少（本窗约 3 条），一致性统计更适合个案复核。
3. 延期按自然日，不含交易日/节假日调整。
4. 「经营计划」语义与法定业绩预告不同，已单独口径处理。

> **Community Project，未经 QuantSkills 官方审核。** 仅量化研究与教育示例，**不构成投资建议**。

License: **MIT**
