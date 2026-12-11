---
name: skill-preferred-stock-monitor
description: 基于 PandaAI 数据，一键输出全市场优先股多维报告（股息率排行/DDM估值/主体聚合/状态分布/成交活跃度/分红记录/信用评级/AT1转股风险）。支持单只查询、名称搜索、主体聚合、分红专题、活跃度筛选。触发词：优先股、股息率、票息、分红记录、固收、资本工具、发行主体、成交活跃、信用评级、DDM、累积、AT1、转股。当用户需要跑优先股数据、拉股息排行、查分红日历、分析银行资本工具时使用。禁止用于纯概念解释、基础知识问答。
---

# 优先股股息 / 评级 / 信用监控

输出全市场 ~73 只 A 股优先股的多维报告（终端 Rich 表格 + HTML ECharts 图表）。

数据源：PandaAI 7 个优先股 API（`detail` / `placement` / `rating` / `shares` / `trading` / `dividend` / `credit_rating`）。

## 快速开始

```bash
pip install panda_data pandas rich jinja2
# 凭证自动从 skill 根目录 .env 读取（优先）或当前目录 .env；
# HTML 产物生成在当前工作目录并打印绝对路径
python ~/.agents/skills/skill-preferred-stock-monitor/scripts/preferred_stock_monitor.py
```

首次运行无环境变量时会交互式询问账号密码，自动保存到 skill 根目录 `.env`。与 `skill-fund-category-overview` 共用登录。

## 命令

```bash
python scripts/preferred_stock_monitor.py                        # 全量报告（终端+HTML）
python scripts/preferred_stock_monitor.py --symbol 140001.SZ     # 单只查询
python scripts/preferred_stock_monitor.py --search 宁行           # 名称搜索
python scripts/preferred_stock_monitor.py --issuer 农行           # 按发行主体
python scripts/preferred_stock_monitor.py --dividend --sort yield  # 分红专题
python scripts/preferred_stock_monitor.py --active --sort amount   # 成交活跃
python scripts/preferred_stock_monitor.py --no-html               # 仅终端
python scripts/preferred_stock_monitor.py --save ./report.html    # 指定输出路径
```

排序：`--sort yield`（票面股息率）| `ddm_yield`（DDM 实际股息率）| `volume`（发行量）| `amount`（募集金额）

## 模块结构

```
scripts/
├── data.py                            # 登录、API 获取、数据处理（DDM/条款）、过滤、排序
├── report.py                          # 终端 Rich 输出 + HTML Jinja2 渲染
├── preferred_stock_monitor.py         # CLI 入口（argparse + 编排）
├── template.html.jinja2               # HTML 报告模板（ECharts 图表）
└── test_preferred_stock_monitor.py    # 单元测试（纯本地 mock，不依赖账号）
```

## 核心模型（修改意见落实）

### DDM 估值

- 每股分红（元）＝ 分红总额(万元) / 股本(万股)（取最近一笔分红）
- DDM 股息率（%）＝ 每股分红 / 面值（通常 100 元）
- 内在价值（元）＝ 每股分红 / 要求回报率（默认 6%，可用环境变量 `DDM_REQUIRED_RETURN` 覆盖）
- 报告中同时展示**票面股息率**与 **DDM 实际股息率**及差值，避免票面利率失真

### 累积 / 非累积股息

- 依据 `is_accumulated` 字段区分：累积优先股拖欠股息需补付，分红预测需谨慎
- 报告提供股息属性分布统计与每只标注

### AT1 与转股稀释

- 依据 `is_convertible` / `is_forced_conversion` / `forced_conversion_price` 识别转股条款
- 风险档位：可转股 / 不可转股（实测数据源 `is_forced_conversion` 与 `is_convertible` 同源，不单列强制转股档）
- 潜在转股股数（万股）＝ 优先股股本(万股) × 面值 / 转股价，用于评估对普通股的稀释压力

### 数据完整性

- 任一接口失败/返回空数据会打印告警（不再静默），报告模块对应置空

## HTML 报告

包含 14 个模块：KPI 数据卡片、股息率排行柱状图（票面 vs DDM 双口径，>6% 红/>5% 橙）、DDM 内在价值 Top10 表、发行主体环形图、进度状态饼图、发行规模柱状图、配售机构饼图、股息属性（累积/非累积）饼图、AT1 转股风险分布饼图、信用评级表、分红记录表、成交活跃度表、全量优先股列表（含股息属性/转股风险列）。

命名规则：`preferred_{用途}_{时间戳}.html`

## 测试

```bash
cd scripts/
python3 test_preferred_stock_monitor.py   # 纯本地 mock，无需 PandaAI 账号
```

覆盖：DDM 计算、累积/非累积分组、AT1 稀释比例、缺失字段容错、接口告警。

## 数据说明

- 命名格式：`[主体简称]优[序号]`（如 宁行优01、农行优1）
