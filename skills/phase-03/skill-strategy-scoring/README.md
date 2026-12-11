# skill-strategy-scoring · 策略打分 Agent

**简体中文** | [English](README.en.md)

> 项目状态：QUANTSKILLS **社区项目（Community Project）**，未经官方审核 / 认证 / 背书。

![tests](https://img.shields.io/badge/offline%20tests-21%20passing-success) ![build](https://img.shields.io/badge/build-evaluation--type-blue) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

给交易策略做「体检报告」：六维评分卡把好坏量化到 0-100 分 + A/B/C/D 评级，替代"拍脑袋看收益曲线"。

## 目录

```text
skill-strategy-scoring/
├── SKILL.md / skill.json / skill.yml / LICENSE / README.md / README.en.md
├── agents/
├── 开发产物/
│   ├── SKILL.md · skill.json · 策略打分示例_龙虎榜策略.md
│   ├── scripts/{strategy_score,datasource,build,render,test,validate_build}.py
│   └── references/{api_guide,quality_evidence}.md
└── 生产产物/
    ├── SKILL.md · 数据库.parquet · sample_dashboard.html
```

## 处理流水线

```mermaid
flowchart TD
    A["📊 策略回测指标 dict<br/>（年化/回撤/夏普/胜率/t/p/样本…）"] --> B{"① validate_metrics<br/>必填/类型/范围校验"}
    B --> C["② score_strategy<br/>六维评分卡逐维打分"]
    C --> D["③ 加权合成 0-100<br/>+ 评级 A/B/C/D"]
    D --> E["④ _diagnose<br/>逐条硬伤诊断"]
    E --> F["⑤ classify → parquet<br/>+ sample_dashboard.html"]
```

## 六维评分卡

| 维度 | 权重 | 核心指标 |
|---|---|---|
| 收益质量 | 20% | 年化收益 / 年化超额 / Calmar |
| 风险控制 | 20% | 最大回撤 / 夏普 / 年化波动 |
| 稳定性 | 15% | 胜率 / 盈亏比 / 最大连亏 |
| 统计显著性 | 15% | t 值 / p 值 / 样本量 / 样本外 |
| 稳健性 | 15% | 分年度一致性 / 参数敏感性 |
| 容量与成本 | 15% | 换手率 / 成本敏感度 / 容量 |

评级：≥80 A ｜ 70-80 B ｜ 55-70 C ｜ <55 D（否决）

## 快速开始

```powershell
cd 开发产物
python scripts/test.py            # 21 项离线测试
python scripts/build.py           # 内置样例 → 生产 parquet + HTML
python scripts/validate_build.py  # 生产产物验收
```

```python
from scripts.build import run
from scripts.strategy_score import score_strategy, format_report

# 单策略打分
res = score_strategy({...指标 dict...})
print(format_report(res))

# 多策略 → 生产 parquet
out = run([{...策略A...}, {...策略B...}], config={"write": True})
```

## 能力

1. 六维评分卡 + 加权合成 + 评级 + 逐条诊断（纯函数，可复现）
2. 反例识别：年化 50% 但 t=0.3/p=0.8/n=50 的"假收益"策略被显著性维度看穿
3. 梯度分档：垃圾 12 → 平庸 37.6 → 尚可 57.9 → 不错 76.5 → 优秀 87.0，单调四档全命中
4. 生产 `数据库.parquet` + `sample_dashboard.html` 看板

## 铁律（专业灵魂）

1. |t|<1.96 或 p>0.05 的收益必须点名「不显著」
2. 成本必须扣，超额 < 成本就是负策略
3. 单段回测必须标注「无样本外，过拟合风险无从排除」
4. 估算指标（缺日频净值的回撤/夏普）必须显式标注，不能当真实值

## 质量

- 离线测试 **21** 项 + 生产 schema 验收（`test.py` + `validate_build.py`）
- 模块化：`strategy_score.py`（评分核心）/ `datasource.py`（指标校验）/ `render.py`（看板）/ `build.py`（编排）
- 反例/梯度/边界测试与断点口径见 `开发产物/references/quality_evidence.md`

> Community Project，仅供量化研究与教育示例，不构成投资建议。
