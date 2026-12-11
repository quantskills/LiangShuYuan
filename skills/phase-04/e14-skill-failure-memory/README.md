# skill-failure-memory · 失败研究记忆

![tests](https://img.shields.io/badge/offline%20tests-32%20passing-success)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)

> **Community Project**，仅供量化研究与教育示例，不构成投资建议。实验结论为合成假设空间上的机制验证。

回答官方任务 **TS202610209727CB**：**失败研究记忆能否减少重复试错？**

## 一句话

把量化研究里「试过但失败」的想法记成一本可检索的**失败档案**，再做对照实验证明：**有档案的研究员比没档案的少重复踩坑、同等预算多找到有效假设，且不因记错条件而误杀有价值变体。**

## 核心结论（实测，50 轮平均，seed 可复现）

| 指标 | 无记忆 | 有记忆 | 变化 |
|---|---|---|---|
| 重复率 | 15.25% | 0% | **-100%** |
| 新有效发现（预算 40 次） | 6.0 | 7.74 | **+1.74** |
| 误拒有价值变体 | — | 条件感知 0 误拒 / 全局拉黑 1 误拒 | 记录条件避免误杀 |

**多条件稳健性**（同一假设空间/预算，换市场条件重跑，50 轮平均）：

| 市场条件 | 无记忆重复率 | 有记忆重复率 | 发现增量 |
|---|---|---|---|
| 趋势市（主口径） | 15.25% | 0% | +1.74 |
| 震荡市 | 15.20% | 0% | +1.48 |
| 熊市 | 14.50% | 0% | +1.46 |
| 全市场 | 15.10% | 0% | +1.56 |

> 四条件下「有记忆重复率降为 0、发现增量全部为正」，证明收益不是单一条件碰巧，而是记忆机制本身稳健。

**价值一句话**：相对「无记忆」冻结基线，有记忆把重复率从约 15% 打到 0，同等预算多发现 1.46~1.74 个有效假设（四条件均成立），且「条件感知检索」避免了「全局拉黑」会误杀跨条件变体的坑。

## 快速开始

```bash
cd 开发产物
python scripts/test.py              # 32 项离线测试
python scripts/build.py             # 跑对照实验，生成生产产物
python scripts/validate_build.py    # 校验生产产物
```

或一键：`powershell -ExecutionPolicy Bypass -File 开发产物\跑通演示.ps1`

依赖：`pandas`、`pyarrow`（无需外部数据、无需账号）。

## 目录结构

```
skill-failure-memory/
├── LICENSE · README(.en).md · SKILL.md · skill.yml · skill.json
├── agents/                        # cursor-rule.mdc / openai.yaml / portable-loader.md
├── 开发产物/
│   ├── SKILL.md · DEMO说明.md · 跑通演示.ps1
│   ├── references/                # api_guide.md + quality_evidence.md
│   └── scripts/                   # memory.py(核心) · datasource · build · render · test · validate_build
└── 生产产物/
    ├── SKILL.md
    ├── 数据库.parquet             # 对照实验每轮搜索明细（400 行）
    ├── 实验摘要.json              # 有/无记忆对照 + 误拒测试结论
    └── sample_dashboard.html      # 看板
```

## 研究方法（为什么这么做）

把「研究搜索」抽象为可复现的对照实验：

1. **假设空间**：100 条策略假设（20% 有效 / 80% 无效），部分有效假设是「条件性」的（如动量在趋势市有效、震荡市失败）
2. **研究员**：固定预算下逐个尝试假设，找有效假设
3. **失败记忆**：记录 `{假设, 失败条件, 证据}`，检索时**按条件匹配**
4. **对照组**：无记忆（失败不记录）vs 有记忆（先查再试）
5. **误拒测试**：验证「条件感知记忆」不误杀跨条件变体，「全局拉黑」会误杀

详见 `开发产物/references/api_guide.md`。

## 数据源与已知限制

- 对照实验基于**合成假设空间**（seed=42），结论是「记忆机制在可复现抽象任务上的收益」，非真实因子库实证
- 稳健性已覆盖「趋势/震荡/熊市/全市场」四条件定量验证；但未引入更多 regime（如牛熊切换/流动性分化）
- 「耗费」以「尝试次数」为代理，未折算真实算力/token/时间成本
- 完整限制清单见 `skill.yml` 的 `known_limitations`

## License

[MIT](./LICENSE) · Community Project
