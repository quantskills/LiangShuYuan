---
name: skill-equity-nature-mapper-production
description: 当需要读取股权性质分类地图的生产结果时，使用此 skill。该 skill 只读取已生成的 Parquet 结果，不重复拉取原始数据或重算分类。
tags: [quant, build, production, equity-nature]
---

# 股权性质分类地图生产结果

## 工具定位
- 工具类型：结果型 BUILD
- 服务对象：agent / Alpha / 人工复盘
- 是否可被 Alpha 调用：是

## 结果文件
- 文件路径：`数据库.parquet`
- 数据格式：Parquet
- 更新频率：建议每日收盘后由 `开发产物/scripts/build.py` 全量刷新
- 生成任务：`python scripts/build.py`

## 主键
```text
trade_date + build_id + target_id + result_type
```

## 字段说明
| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | string | 结果生成日期 |
| build_id | string | 固定 `ENM` |
| build_name | string | 固定 `equity-nature-mapper` |
| target_id | string | 股票代码（同 symbol） |
| result_type | string | 固定 `equity_nature_map` |
| result_value | string | 标准化股权性质 |
| result_json | string | JSON：symbol/name/full_name/company_nature/nature_group |
| source_data_date | string | 源数据日期 |
| data_version | string | 数据版本 |
| update_time | string | 结果生成时间 |
| symbol | string | 股票代码 |
| name | string | 证券简称 |
| full_name | string | 公司全称 |
| company_nature | string | 标准化股权性质 |
| nature_group | string | 一级分组 |
| introduction | string | 公司简介 |

## 读取规则
交易 agent 只读取 `数据库.parquet`。可按 `nature_group` / `company_nature` / `symbol` 过滤。

```python
import pandas as pd

df = pd.read_parquet("数据库.parquet")
latest = df[df["trade_date"].eq(df["trade_date"].max())]

# 查单票
row = latest[latest["symbol"].eq("000001.SZ")]

# 取国资池
soe = latest[latest["nature_group"].eq("国资")][["symbol", "name", "company_nature"]]
```

## 禁止行为
- 不允许在生产读取环节重新拉取原始数据
- 不允许在生产读取环节重新计算分类
- 不允许手工修改 `数据库.parquet`
- 生产结果异常时必须提示数据日期与异常原因
