# F7 横截面期货因子提交说明

## 项目概述

本文件夹为 F7 横截面期货因子的完整提交包。F7 因子名称为 `Scientific Broker Pool Consensus Follow Factor`，核心思想是从期货主力合约的席位持仓变化中筛选核心席位池，并判断这些核心席位在多空方向上是否形成一致共识。

如果核心席位的方向一致性越强、参与席位越充分、共识方向的持仓权重越集中，则因子绝对值越高。正因子值表示核心席位共识偏多，负因子值表示核心席位共识偏空。

## 建议查看顺序

1. 打开 `factor_report.html` 查看正式因子报告。
2. 查看 `生产产物/` 中的最终因子结果。
3. 如需检查代码实现和复现流程，查看 `开发产物/`。
4. 如需查看验收结果，查看 `harness_report.md` 或 `验收摘要.md`。

## 目录结构

```text
F7_Lei_cross_section/
├── README.md
├── factor_report.html
├── 验收摘要.md
├── harness_report.md
├── harness_report.json
├── 生产产物/
│   ├── SKILL.md
│   ├── 数据库.parquet
│   └── factor_result.csv
├── 开发产物/
│   ├── SKILL.md
│   ├── main_factor_panel.csv
│   ├── dominant_contract_map.csv
│   ├── scientific_broker_pool.csv
│   ├── references/
│   └── scripts/
├── 展示图片/
├── outputs_scientific_broker_pool/
└── outputs_core_broker/
```

## 核心文件说明

| 文件或目录 | 说明 |
|---|---|
| `factor_report.html` | 正式因子报告，包含因子定义、计算逻辑、Rank IC、覆盖率、分组收益、最新截面和数据来源。 |
| `生产产物/数据库.parquet` | 最终生产版因子结果，适合作为机器读取的标准提交产物。 |
| `生产产物/factor_result.csv` | 与 Parquet 对应的 CSV 版本，便于人工查看。 |
| `开发产物/scripts/factor.py` | 因子生成脚本。 |
| `开发产物/scripts/validate.py` | 因子验证脚本。 |
| `开发产物/scripts/backtest.py` | 回测与 Rank IC 分析脚本。 |
| `开发产物/scripts/generate_factor_report.py` | HTML 因子报告生成脚本。 |
| `开发产物/scripts/harness.py` | 交付验收脚本。 |
| `展示图片/` | 因子覆盖率、分布、Rank IC、分组收益等展示图。 |

## 因子定义

对每个 `underlying + trade_date + dominant_contract`，先选出该品种的核心席位池，再根据席位多头和空头持仓变化计算统一方向上的 directional change。

简化公式如下：

```text
directional_change = change_oi(long) - change_oi(short)
broker_direction = sign(sum(directional_change by broker))

bullish_weight = 偏多核心席位的持仓权重
bearish_weight = 偏空核心席位的持仓权重

consensus_direction = 1 if bullish_weight >= bearish_weight else -1
consensus_ratio = max(bullish_weight, bearish_weight) / total_directional_weight
breadth = max(bullish_broker_count, bearish_broker_count) / active_core_brokers

factor_value = consensus_direction * consensus_ratio * breadth
signal = consensus_direction if consensus_ratio >= consensus_threshold else 0
```

其中：

- `factor_value > 0`：核心席位共识偏多。
- `factor_value < 0`：核心席位共识偏空。
- `consensus_ratio`：多空共识中占优一侧的权重比例。
- `breadth`：占优方向的席位数量广度。
- `signal`：经过共识阈值过滤后的方向信号。

## 样本与结果摘要

- 样本行数：3,761
- 有效覆盖品种：67
- 主力合约数量：139
- 样本区间：2025-01-02 至 2025-03-31
- 核心席位选择方式：按品种动态筛选，依据主力合约持仓参与度和活跃度确定核心席位池。
- 平均每个品种选取核心席位数：约 12 个。

Rank IC 摘要：

| horizon | days | mean_rank_ic | median_rank_ic | positive_ratio |
|---|---:|---:|---:|---:|
| 1D | 57 | 0.0182 | 0.0532 | 56.14% |
| 5D | 57 | 0.0099 | 0.0133 | 50.88% |
| 10D | 57 | 0.0071 | 0.0250 | 54.39% |

从当前样本看，1D horizon 的平均 Rank IC 相对最高，说明该因子在短周期横截面排序上表现更明显。

## 复现方式

如需重新生成生产因子结果，可在 `开发产物/` 目录下运行：

```bash
python3 scripts/factor.py --symbols-file references/futures_universe_78.csv --output-dir ../生产产物
```

如需重新生成 HTML 因子报告，可在 `开发产物/` 目录下运行：

```bash
python3 scripts/generate_factor_report.py
```

如需执行交付验收，可在 `开发产物/` 目录下运行：

```bash
python3 scripts/harness.py --root ..
```

## 提交说明

本文件夹已经包含报告、生产产物、开发代码、展示图和验收结果，可作为完整作业提交包使用。建议提交时保留整个 `F7_Lei_cross_section` 文件夹结构，不要只提交单个 HTML 或单个 CSV 文件。
