# API 指南 · disclosure-calendar

## 数据源

必须使用 PandaAI data（`panda_data`）。禁止个人临时整理表作为正式输入。

| 接口 | 用途 | 关键字段 |
|---|---|---|
| `get_stock_disclosure_date` | 定期报告披露日历 | symbol, name, end_date, expected_disclosure_date, actual_disclosure_date, first/second/third_change_date |
| `get_fina_forecast` | 业绩预告 | symbol, end_date, info_date, forecast_type, forecast_np_floor, forecast_np_ceiling |
| `get_fina_performance` | 业绩快报/业绩 | symbol, end_date, info_date, net_profit_parent |

对齐键：`(symbol, end_date)`。同一报告期多条预告/快报时保留最新 `info_date`。

## 鉴权

```powershell
$env:PANDA_DATA_USERNAME="..."
$env:PANDA_DATA_PASSWORD="..."
# 可选
$env:PANDA_DATA_BASE_URL="http://pandadata.pandaaiquant.com"
```

禁止在仓库中硬编码账号密码。

## 调用示例

```python
from scripts.build import run, validate_input

validate_input({"start_date": "20250101", "end_date": "20250630"})
out = run(
    {"start_date": "20250101", "end_date": "20250630"},
    config={"write": True},
)
print(out["summary"])
```

离线/单测可注入 `config={"frames": {...}, "write": False}`。

## 输出契约

见根目录 / 开发产物 `SKILL.md` 与 `OUTPUT_COLUMNS`。生产验收：`python scripts/validate_build.py`。
