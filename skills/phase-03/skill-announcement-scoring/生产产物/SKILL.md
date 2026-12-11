---
name: skill-announcement-scoring-production
description: 当需要读取公告利好利空打分结果（-100~+100 分数 + 方向）时，使用此 skill。该 skill 只读取已生成的 Parquet / CSV 结果，不重复打分。
tags: [quant, build, production, announcement, sentiment, scoring]
---

# 公告利好利空打分生产结果

## 工具定位
- 工具类型：信号型 BUILD
- 服务对象：agent / Alpha / 人工复盘
- 是否可被 Alpha 调用：是

## 结果文件
- 文件路径：`数据库.parquet`（LLM 版 142 条，与 CSV 同源）+ `公告LLM打分表_20260919.csv`（LLM 版 142 条）
- 数据格式：Parquet + CSV
- 更新频率：每日收盘后由 `开发产物/scripts/build.py` 重跑
- 生成任务：`python 开发产物/scripts/build.py`

## 主键
```text
trade_date + build_id + target_id + result_type + title
```

## 字段说明

| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | string | 公告日期 |
| build_id | string | 固定 `ANN` |
| build_name | string | 固定 `announcement-scoring` |
| target_id | string | 股票代码 |
| result_type | string | 固定 `announcement_score` |
| result_value | int | 分数 -100（强利空）~ +100（强利好） |
| direction | string | 利好/利空/中性 |
| name | string | 证券简称 |
| title | string | 公告标题 |
| reason | string | 打分理由 |
| data_version | string | `announcement-scoring-v1` |
| update_time | string | 结果生成时间 |

## 读取规则

```python
import pandas as pd

df = pd.read_parquet("数据库.parquet")

# 利好榜（分数 > 0，降序）
pos = df[df["result_value"] > 0].sort_values("result_value", ascending=False)

# 利空榜（分数 < 0，升序）
neg = df[df["result_value"] < 0].sort_values("result_value")

# 某只股票当日所有公告打分
df[df["target_id"].eq("301309")]
```

## 禁止行为
- 不允许在生产读取环节重复打分
- 不允许手工修改 `数据库.parquet` / 打分 CSV
- 生产结果异常时必须提示数据日期与异常原因
