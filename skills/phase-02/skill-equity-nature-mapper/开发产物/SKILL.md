---
name: skill-equity-nature-mapper
description: 当需要查询、分类或映射 A 股公司股权性质（国资/民营/外资等）时，使用此 skill。支持从 PandaAI data 拉取股权性质、标准化分类、生成分类地图，并落地生产 parquet 供 agent / Alpha 读取。
tags: [quant, build, development, equity-nature, corporate-action]
---

# 股权性质分类地图

## 工具定位
- 工具类型：数据处理型 + 结果型 BUILD
- 解决问题：把 A 股公司股权性质整理成可检索的分类地图，供筛选、归因、风控和 Alpha 特征使用
- 使用对象：agent / Alpha / 人工分析
- 作业编号：第二期标黄任务 `skill-equity-nature-mapper`（2 星）

## 适用场景
- 当用户需要按国资/民营/外资等性质筛选股票池时
- 当 Alpha 需要股权性质作为截面特征或分组标签时
- 当交易 agent 需要快速查询某只股票的企业性质时

## 输入
BUILD 输入来自 PandaAI data（作业指定 `get_stock_equity_nature`；当前 SDK 实际为 `get_equity_nature`），或调用方传入已对齐字段的 DataFrame。

| 字段 | 类型 | 说明 |
|---|---|---|
| symbol | str | 股票代码 |
| name | str | 证券简称 |
| full_name | str | 公司全称 |
| company_nature | str | 股权/企业性质 |
| introduction | str | 公司简介（可选） |

## 输出
| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | str | 结果生成日期 |
| build_id | str | 固定 `ENM` |
| build_name | str | 固定 `equity-nature-mapper` |
| target_id | str | 股票代码 |
| result_type | str | 固定 `equity_nature_map` |
| result_value | str | 标准化后的 `company_nature` |
| result_json | str | 含 symbol/name/nature/group 的 JSON |
| nature_group | str | 一级分组：国资/民营/公众/外资/合资/集体/其他/未知 |
| data_version | str | 数据版本 |
| update_time | str | 生成时间 |

## 调用方式

```powershell
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"

cd 开发产物
python scripts/test.py
python scripts/build.py
```

```python
from scripts.build import run

# 全市场拉数并落盘
out = run(None, config={"write": True})

# 仅对调用方已有表做分类（不联网）
out = run(df, config={"write": False})
```

## 可被 Alpha 调用
- 是
- 调用限制：优先读生产 parquet；确需即时分类时再调用 `run()`
- 依赖数据：PandaAI 股权性质接口

## 是否需要生产结果
- 是否生成 `数据库.parquet`：是（结果型）
- 更新频率：建议每日收盘后全量刷新
- 字段结构：见上方输出表；详情见生产版 `SKILL.md`

## 验收要求
- 提供标准 `run(input_data, config=None)` 与 `validate_input`
- 输入异常必须明确报错
- 必须有 `test.py` 覆盖正常/异常/空数据
- 必须使用 PandaAI data 或调用方标准结构化数据
- 结果型必须交付可读的 `数据库.parquet`

## 依赖
- Python 3.10+
- panda_data
- pandas / pyarrow
