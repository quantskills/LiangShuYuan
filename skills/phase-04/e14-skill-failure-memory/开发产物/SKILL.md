---
name: skill-failure-memory
description: >-
  失败研究记忆（开发版）：核心引擎 memory.py 与六件套脚本的完整说明、API 口径、
  数据版本、输入输出索引与失败边界。供 claude-code/codex/cursor 调用。
---

# skill-failure-memory · 开发产物说明

## 目录结构

```
开发产物/
├── SKILL.md                 # 本文件（开发版说明）
├── DEMO说明.md              # 一键跑通演示
├── 跑通演示.ps1             # PowerShell 一键执行 test+build+validate
├── references/
│   ├── api_guide.md         # API 口径（类/函数/字段/单位）
│   └── quality_evidence.md  # 质量证据（实测数字 + 已知限制 + 断点口径）
└── scripts/
    ├── memory.py            # 核心引擎（假设空间/记忆库/研究员/对照实验/误拒测试）
    ├── datasource.py        # 版本化数据源 + 输入校验
    ├── build.py             # 编排：对照实验 + 误拒测试 → parquet + 摘要 + 看板
    ├── render.py            # 看板渲染（纯静态 HTML）
    ├── test.py              # 32 项离线测试
    └── validate_build.py    # 生产产物校验
```

## 核心引擎 memory.py

### 数据结构

| 类 | 字段 | 说明 |
|---|---|---|
| `Hypothesis` | id / name / regime / true_result / fail_regimes | 一条策略假设；`true_result` 是上帝视角真相 |
| `FailureRecord` | hypothesis_id / condition / evidence / trial | 一条失败证据，`condition` 记录失败适用条件 |
| `FailureMemory` | scope / records | 可检索记忆库；scope=`conditional`(默认) 或 `global` |
| `RunResult` | trials / duplicates / discoveries / duplicate_rate / rejected_valid_variants | 一次搜索运行统计 |

### 关键函数

| 函数 | 作用 | 口径 |
|---|---|---|
| `build_hypothesis_space(seed, n)` | 构造假设空间 | 20% valid / 80% invalid，约 30% 有效假设含条件性失败 |
| `run_search(space, condition, budget, use_memory, seed, memory_scope)` | 单次搜索 | 固定预算下逐个尝试，返回 RunResult |
| `run_experiment(space, condition, budget, rounds, seed)` | 对照实验 | 无记忆 vs 有记忆各 rounds 轮取平均 |
| `test_variant_rejection()` | 误拒测试 | 条件感知 vs 全局拉黑 |

### 重复率定义

`duplicate_rate = 重复尝试已失败假设的次数 / 总尝试次数`

- 无记忆：随机挑候选，失败不记录，可能重复踩同一坑 → 重复率 > 0
- 有记忆：先查记忆库跳过「当前条件下已知失败」→ 重复率 = 0

## 数据版本

- `DATA_VERSION = "failure-memory-v1"`：锁定假设空间构造算法 + seed=42
- 升级构造规则必须递增版本，不覆盖旧记录

## 输入输出索引

| 步骤 | 输入 | 输出 |
|---|---|---|
| build.py | 内置假设空间 | 数据库.parquet + 实验摘要.json + sample_dashboard.html |
| test.py | 内置 + 生产产物（若存在） | 32 项 PASS/FAIL |
| validate_build.py | 数据库.parquet + 实验摘要.json | schema/主键/口径校验 |

## 失败边界

- 假设空间为合成数据，结论不直接外推到真实因子库
- 对照实验已覆盖「趋势/震荡/熊市/全市场」四条件定量验证；未引入更多 regime 类型
- 耗费用「尝试次数」代理，未折算真实成本

> Community Project，仅供量化研究与教育示例，不构成投资建议。
