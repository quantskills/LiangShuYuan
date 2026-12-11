# Research bundle 输出契约

机器可读规范位于 `output_schema.json`，版本固定为 `1.0.0`。所有脚本以 UTF-8 JSON 读写；未知值使用 `null`，不得使用 0、空日期或猜测值代替。

## 顶层结构

```json
{
  "schema_version": "1.0.0",
  "research_status": "complete",
  "research_question": "Analyze litigation risks of Tesla in the last 12 months.",
  "language": "en",
  "as_of_date": "2026-07-21",
  "period": {"start_date": "2025-07-21", "end_date": "2026-07-21"},
  "entity": {},
  "coverage": {},
  "sources": [],
  "cases": [],
  "unverified_claims": [],
  "entity_summary": {},
  "disclaimer": ""
}
```

## 关键约束

- `sources[].id` 在 bundle 内唯一；所有 `source_ids` 必须引用已有 ID。
- `research_status` 区分 `complete`（有已确认案件）、`no_verified_events`（实体已确认但覆盖内无已验证事件）和 `entity_unresolved`（实体无法唯一确认，停止归集与评分）。
- `coverage.search_log[]` 记录检索路由、辖区、URL、核对日期、查询摘要和访问状态；无匹配、登录要求、未授权付费、接口不可用等状态不能只藏在自由文本里。
- `cases[].field_source_ids` 分别引用案件标题、类型、主题、辖区、机构和案号的证据；值为 `null` 或空主题时对应数组可为空，其他字段必须有来源。
- `cases[]` 只接收至少一个 Tier 1/2 来源确认的案件。
- Tier 3/4 单独支持的内容进入 `unverified_claims`，不得产生评分。
- 日期使用 `YYYY-MM-DD`；期间起始日不得晚于结束日，结束日不得晚于 `as_of_date`。
- 时间线用 `event_status=occurred|scheduled` 区分已发生与已排期事项；只有来源明确支持的 `scheduled` 事项可以晚于 `as_of_date`。
- `financial_exposure.amount` 为非负数；索赔、罚款、判决、和解等含义由 `basis` 表示。
- 每个评分因子固定权重、理由和来源 ID；未知分数为 `null`。
- `entity_summary` 只汇总案件数、严重度数量、最高案件分和定性综合，不生成公司总分。
- `cases: []` 是合法结果，必须同时提供检索覆盖、限制和空结果说明。

## 事实与分析

时间线、当事人、财务敞口、当前状态和评分因子均携带来源引用。投资影响属于研究分析，必须引用其所依据的事实来源，并在 `uncertainties` 中列明缺失数据和替代解释。

## 监控事项

每项监控记录包含要观察的事项、触发条件、建议来源和建议频率。它只用于 memo，不代表 Skill 创建了后台任务。
