---
name: skill-announcement-scoring
description: 当需要判断 A 股公司公告的利好利空方向与强度时，使用此 skill。支持规则版（rule_score.py 纯标题关键词，可复现）与 LLM 版（DeepSeek 读正文）双通道，输出 -100~+100 分数 + 方向 + 理由，并落地生产 parquet。
tags: [quant, build, development, announcement, sentiment, scoring, llm]
---

# 公司公告利好利空打分

## 工具定位
- 工具类型：信号型 BUILD
- 解决问题：把「读公告、判断利好利空」这件靠经验的事，变成可复现的双通道打分规则
- 使用对象：agent / Alpha / 人工复盘
- 作业编号：EVO forge 交付（公告利好利空打分 agent）

## 数据现实（PandaData 无公告原文，东财 API 可抓）

PandaData 220+ 接口**无公告原文**；公告正文经东财公开 API 抓取（沙箱无外网时离线导入）。规则版只依赖标题，LLM 版读正文。

## 核心框架

```
公告数据（日期|代码|名称|标题，见 datasource.py）
   ↓ ① validate_input：四元组校验
   ↓ ② rule_score.score_rows：规则打分（利空→过程文件→利好→中性 优先级）
   ↓ ③ 可选 LLM 版：DeepSeek 读正文精判（离线，结果见公告LLM打分表 CSV）
   ↓ ④ BUILD 生产 parquet + HTML 看板（利好/利空榜）
```

### 模块职责

| 模块 | 职责 |
|---|---|
| `rule_score.py` | 规则打分核心：`score_title` / `score_rows`（纯函数零 IO） |
| `datasource.py` | 公告数据读取、`load_announcements`、`fetch_eastmoney_announcements` |
| `render.py` | `sample_dashboard.html` 暗色看板（利好/利空榜，涨红跌绿） |
| `build.py` | `run` / `validate_input` / CLI 入口 |

## 适用场景
- 当用户给出公告标题/正文，要求判断利好利空时
- 当上游 agent 需要公告情绪信号做事件驱动选股时
- 当需要批量给全市场公告打分、输出利好/利空榜单时

## 输入
公告记录 `(date, code, name, title)` 四元组列表，或公告数据文件（`日期|代码|名称|公告标题`）。

## 输出

| 字段 | 类型 | 说明 |
|---|---|---|
| trade_date | str | 公告日期 |
| build_id | str | 固定 `ANN` |
| build_name | str | 固定 `announcement-scoring` |
| target_id | str | 股票代码 |
| result_type | str | 固定 `announcement_score` |
| result_value | int | 分数 -100~+100 |
| direction | str | 利好/利空/中性 |
| name | str | 证券简称 |
| title | str | 公告标题 |
| reason | str | 打分理由 |
| data_version | str | `announcement-scoring-v1` |
| update_time | str | 生成时间 |

## 调用方式

```powershell
cd 开发产物
python scripts/test.py
python scripts/build.py           # 默认读 references/公告数据_20260919.txt 全量 142 条
python scripts/validate_build.py
```

```python
from scripts.rule_score import score_title, score_rows
from scripts.build import run

score, direction, reason = score_title("关于终止发行股份购买资产...的公告")

out = run([("20260919", "301309", "万得凯", "...终止...公告")], config={"write": True})
```

## Agent 执行规则

1. 优先读生产 `数据库.parquet`，不在查询时重复打分。
2. 铁律：方向优先于强度（终止重组必须利空）；理由必须落到公告内容；诚实标注数据来源。
3. 规则版与 LLM 版并行使用：规则版粗筛方向，LLM 版精判模糊边界（定增/过程性）。
4. 无数据时提示用户粘贴公告，或说明「沙箱无外网时需外部导入」。

## 可被 Alpha 调用
- 是
- 调用限制：优先读生产 parquet；确需即时打分再调用 `score_title()` / `score_rows()`
- 依赖数据：公告标题（规则版）/ 公告正文（LLM 版）

## 是否需要生产结果
- 是否生成 `数据库.parquet`：是（信号型）
- 更新频率：每日收盘后抓取当日公告重跑
- 字段结构：见上方输出表；详情见生产版 `SKILL.md`

## 验收要求
- 提供标准 `run(input_data, config=None)` 与 `validate_input`
- 输入异常必须明确报错
- `test.py` ≥20 项离线测试（实际 23 项）
- 关键：过程性文件判断先于利好（防「收购XX的核查意见」误判）

## 依赖
- Python 3.10+
- pandas / pyarrow（仅生产落盘用；打分核心纯标准库）

## 数据边界 / 免责

**已知限制**：① 公告为单日快照非长期面板；② LLM 打分 ±10 语义误差；③ 规则版依赖标题；
④ 沙箱无外网需外部抓取。

> 仅量化研究与教育示例，**不构成投资建议**。打分结果为模型判断，非事实认定。
