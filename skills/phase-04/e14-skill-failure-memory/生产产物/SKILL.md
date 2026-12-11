---
name: skill-failure-memory
description: >-
  失败研究记忆（生产版）：生产产物（parquet/摘要/看板）的读取规则、schema 口径、
  主键与禁止行为。数据与开发产物同源，build.py 可重新生成。
---

# skill-failure-memory · 生产产物说明

## 产物清单

| 文件 | 内容 |
|---|---|
| `数据库.parquet` | 对照实验每轮搜索明细（400 行 = 50 轮 × 有/无记忆两组 × 4 条件） |
| `实验摘要.json` | 有/无记忆对照（主口径趋势市）+ 四条件稳健性 + 误拒测试结论 |
| `sample_dashboard.html` | 看板（六维对比卡片 + 四条件稳健性表 + 明细表） |

## parquet schema

| 列 | 类型 | 说明 |
|---|---|---|
| build_id | str | 构建标识 `failure-memory-20261117` |
| data_version | str | 数据版本 `failure-memory-v1` |
| round | int | 轮次 0~49 |
| memory | str | `no_memory` / `with_memory` |
| condition | str | 市场条件（趋势市/震荡市/熊市/全市场） |
| budget | int | 固定预算（40） |
| trials | int | 实际尝试次数 |
| duplicates | int | 重复尝试已失败假设次数 |
| duplicate_rate | float | 重复率 = duplicates / trials |
| discoveries | int | 找到的有效假设数 |
| rejected_valid_variants | int | 误拒有价值变体数 |

## 主键

`(round, memory, condition)` 唯一。

## 读取规则

```python
import pandas as pd
df = pd.read_parquet("数据库.parquet")
no_mem = df[df["memory"] == "no_memory"]       # 无记忆组
with_mem = df[df["memory"] == "with_memory"]   # 有记忆组
```

## 禁止行为

- 禁止手工编辑 parquet / 摘要 JSON，数据一律由 `build.py` 生成（保证与开发产物同源）
- 禁止修改 `DATA_VERSION` 而不递增版本号
- 禁止把「合成假设空间上的结论」当作真实市场的收益承诺

> Community Project，仅供量化研究与教育示例，不构成投资建议。
