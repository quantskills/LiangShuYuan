---
name: alpha-build-production-read
description: 只读查询 Alpha 健康摘要 BUILD Parquet；不写库、不调用监控或数据 SDK。
---
# Alpha BUILD production read interface

本目录的 `数据库.parquet` 是由脚本生成的合成健康摘要样例，不代表正式生产编号或真实生产数据。本生产读取版只执行只读查询；导出接口和写入约定见 `../references/api_guide.md`。

```python
import json
from alpha_health_monitor.scripts.production import query_results

rows = query_results("alpha_health_monitor/production/数据库.parquet", {"alpha_version": "v1"})
if not rows:
    print("没有匹配的健康摘要")
for row in rows:
    payload = json.loads(row["result_json"])
    print(row["trade_date"], row["result_value"], payload["alerts"])
```

无匹配时返回 `[]`；数据库文件不存在或无法读取时抛出错误，不会创建或修改文件。`query_results` 只读 Parquet，支持白名单等值过滤，不导入监控、runner、SDK，也不访问网络。

| 字段 | 含义 |
|---|---|
| `alpha_name` | Alpha 名称 |
| `alpha_version` | Alpha 版本 |
| `trade_date` | 健康摘要对应交易日 |
| `target_id` | 固定为 `health_summary` |
| `data_version` | BUILD 工具/数据契约版本，不是 Alpha 版本 |
| `result_type` | 固定为 `health_summary` |
| `result_value` | 健康摘要：`1.0` 表示 healthy，`0.0` 表示 unhealthy |
| `risk_flag` | 是否存在风险告警 |
| `result_json` | 完整告警、恢复、趋势和来源标记的 JSON 字符串 |

稳定键是 `alpha_name`、`alpha_version`、`trade_date` 与固定 `target_id`，所以每个 Alpha/version/date 只有一条健康摘要。解析 `result_json` 的最小示例：

```python
payload = json.loads(rows[0]["result_json"])
alerts = payload["alerts"]
recoveries = payload["recoveries"]
trend = payload["trend"]
source_markers = payload["source_markers"]
```
