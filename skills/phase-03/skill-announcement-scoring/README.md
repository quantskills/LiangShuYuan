# skill-announcement-scoring · 公告利好利空打分 Agent

**简体中文** | [English](README.en.md)

> 项目状态：QUANTSKILLS **社区项目（Community Project）**，未经官方审核 / 认证 / 背书。

![tests](https://img.shields.io/badge/offline%20tests-23%20passing-success) ![build](https://img.shields.io/badge/build-signal--type-blue) ![coverage](https://img.shields.io/badge/coverage-142%20announcements-informational) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

读 A 股公告（标题 / 正文），判断利好利空方向与强度，输出 `-100（强利空）~ +100（强利好）` 分数 + 方向 + 理由。

## 目录

```text
skill-announcement-scoring/
├── SKILL.md / skill.json / skill.yml / LICENSE / README.md / README.en.md
├── agents/
├── 开发产物/
│   ├── SKILL.md · skill.json
│   ├── scripts/{rule_score,datasource,build,render,test,validate_build}.py
│   └── references/{api_guide,quality_evidence}.md · 公告数据_20260919.txt
└── 生产产物/
    ├── SKILL.md · 数据库.parquet · sample_dashboard.html
    └── 公告LLM打分表_20260919.csv · 公告规则打分表_20260919.csv
```

## 处理流水线

```mermaid
flowchart TD
    A["📄 公告数据<br/>日期|代码|名称|标题"] --> B{"① validate_input<br/>四元组校验"}
    B --> C["② rule_score.score_rows<br/>利空→过程文件→利好→中性"]
    C --> D["③ 可选 LLM 版<br/>DeepSeek 读正文精判"]
    D --> E["④ 个股聚合<br/>利好/利空榜"]
    E --> F["⑤ classify → parquet<br/>+ sample_dashboard.html"]
```

## 双通道打分

| 通道 | 实现 | 特点 |
|---|---|---|
| **规则版** | `开发产物/scripts/rule_score.py` | 纯函数、零依赖、可复现、零成本（12 条量化先验） |
| **LLM 版** | DeepSeek-V4-pro 逐条读正文 | 语义理解正文、强度更准，方向一致率 70.4% |

## 快速开始

```powershell
cd 开发产物
python scripts/test.py            # 23 项离线测试
python scripts/build.py           # 全量 142 条 → 生产 parquet + HTML
python scripts/validate_build.py  # 生产产物验收
```

```python
from scripts.rule_score import score_title
score, direction, reason = score_title("关于终止发行股份购买资产...的公告")
```

## 实测产物（2026-09-19 全市场资本运作公告 142 条）

- `生产产物/公告LLM打分表_20260919.csv` —— LLM 版 142 条（利好 38 / 利空 9 / 中性 95）
- `生产产物/数据库.parquet` —— LLM 版最终口径，与 CSV 同源（利好 38 / 利空 9 / 中性 95）
- 方向判断 0 失误：终止重组/收购、风险提示全判利空，重组预案/收购/受理全判利好

## 能力

1. 双通道打分（规则可复现 + LLM 读正文精判）
2. 过程性文件优先级修正：防「收购XX的核查意见」误判利好
3. 方向 0 失误 + 理由真读正文（含 81%/67.8%/87.6% 等正文才有的数字）

## 质量

- 离线测试 **23** 项 + 生产 schema 验收
- 模块化：`rule_score.py` / `datasource.py` / `render.py` / `build.py`
- 双通道口径与方向一致率见 `开发产物/references/quality_evidence.md`

## 数据源与已知限制

**数据源**：东方财富公告 API（外部抓取，含正文）→ 规则版 `rule_score.py`（纯标题）+ LLM 版 DeepSeek-V4-pro（读正文）。

**已知限制**：

1. 公告为 2026-09-19 单日快照，代表打分能力而非预测能力。
2. LLM 打分不可完全复现（同一公告不同模型 ±10 分）。
3. 规则版依赖标题，模糊边界（定增/过程性）方向一致率约 70%，需 LLM 精判。
4. 沙箱无外网，公告需外部抓取后离线导入。

> Community Project，仅供量化研究与教育示例，不构成投资建议。打分结果为模型判断，非事实认定。
