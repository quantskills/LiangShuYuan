# 可复现研究示例

该示例不需要 PandaData 账号，用于验证 Research 的来源区分、筛选、图表和导出。

1. 调用 `pandaai_research_create`，标题为“PandaAI RC 银行复盘”。
2. 调用 `pandaai_research_save_dataset`：

```json
{
  "notebook_id": "<上一步返回的 id>",
  "name": "模拟日线",
  "kind": "source",
  "source_provider": "PandaData Mock",
  "source_method": "get_stock_daily",
  "source_parameters": { "symbol": "000001.SZ", "start_date": "20250102", "end_date": "20250103" },
  "source_retrieved_at": "2025-01-03T08:00:00Z",
  "source_as_of": "20250103",
  "source_result_ref": "sha256:example-only",
  "rows": [
    { "date": "20250102", "open": 10, "high": 11, "low": 9.8, "close": 10.6, "volume": 100000 },
    { "date": "20250103", "open": 10.6, "high": 11.2, "low": 10.4, "close": 11, "volume": 120000 }
  ]
}
```

3. 调用 `pandaai_research_add_chart`，使用 `line`、X=`date`、Y=`close`。
4. 在设置 → PandaAI Research 打开工作区，按 `close` 排序并尝试 area、bar、scatter、candlestick。
5. 导出 Markdown、HTML、CSV 与 XLSX。
6. 确认 Markdown/HTML 把数据集标成“原始事实”，把备注标成“模型推断/人工判断”；XLSX 包含 `PandaAI Sources`。

真实 PandaData 场景使用相同步骤，但数据来自 `search_methods → get_method_doc → call_pandadata`，并保留真实方法、参数、查询时间、截止日期和结果引用。
