---
name: skill-fund-category-overview
description: 基于 PandaAI 数据，一键输出全市场基金分类总览报告（分类结构/费率分布/状态分布/基金列表）。支持交互式登录、ECharts 图表、AI 数据洞察。当用户需要了解中国基金市场全貌、搜索基金、或生成专业 HTML 报告时使用。
---

# 全品类基金分类总览 (Fund Category Overview)

一键输出全市场基金的四维报告 + ECharts 图表 + AI 洞察。支持搜索单只基金、关键词搜索、类型过滤，结果 ≤ 200 只时自动显示基金列表。

数据源：PandaAI `getAllFunds` API（~31,000+ 只基金，秒出）。

## 前置条件

### 1. 安装依赖

```bash
pip install panda_data pandas rich jinja2
```

### 2. 首次运行

**不需要手动配置环境变量**——第一次直接运行，会交互式询问账号密码并保存到 `.env`（存到 skill 根目录）：

```bash
python scripts/fund_overview.py

🔑 未检测到登录信息，请输入 PandaAI 账号：
  账号: 你的账号
  密码: ********
  保存到 .env 文件？(y/n, 默认 y): y
✅ 账号已保存到 .env
```

之后会自动读取，不再需要输入。

> **从任意目录运行**：登录凭证自动从 skill 根目录 `.env` 读取（优先），其次当前目录；
> HTML 产物生成在当前工作目录（agent 工作区），并打印绝对路径，可用 `--save` 指定路径。

## 命令用法

### 全量报告（终端 + HTML）

```bash
python scripts/fund_overview.py
```

输出：终端格式化表格 + HTML 文件（`fund_全量_YYYYMMDD_HHMMSS.html`）

### 按基金类型过滤

```bash
# 按 fund_type 大类
python scripts/fund_overview.py --fund-type 股票型
python scripts/fund_overview.py --fund-type 债券型
python scripts/fund_overview.py --fund-type 混合型

# 按子类标签（名称匹配）
python scripts/fund_overview.py --fund-type ETF
python scripts/fund_overview.py --fund-type LOF
python scripts/fund_overview.py --fund-type FOF
```

### 搜索与查询

```bash
# 按基金代码查询单只（显示完整信息卡片）
python scripts/fund_overview.py --symbol 110011.OF

# 按名称搜索（结果 ≤ 200 只时显示基金列表）
python scripts/fund_overview.py --search 纳斯达克
python scripts/fund_overview.py --search 华夏
python scripts/fund_overview.py --search 稀有金属
```

### 输出控制

```bash
# 只输出终端
python scripts/fund_overview.py --no-html

# 只生成 HTML
python scripts/fund_overview.py --output html

# 指定保存路径
python scripts/fund_overview.py --save ./my_report.html
```

## HTML 报告特性

HTML 报告采用 **Stripe 风格设计**（indigo 主色 `#533afd`，蓝色调中性色，16px 圆角卡片，等宽数字），包含：

| 模块 | 说明 |
|:-----|:------|
| 🏦 **数据卡片** | 基金总数、类型数、ETF 数量、运作中占比 |
| 🤖 **AI 洞察** | 5 条数据驱动的市场分析洞察（紫色渐变卡片） |
| 🥧 **基金类型饼图** | ECharts 环形图，显示各类型占比 |
| 📊 **费率柱状图** | ECharts 柱状图，indigo 配色 |
| 📊 **状态柱状图** | ECharts 柱状图，三色分别表示运作中/清盘/暂停 |
| 📋 **基金列表** | 搜索结果 ≤ 200 只时显示，可滚动 |

HTML 文件命名规则：`fund_{用途}_{时间戳}.html`

| 示例 | 说明 |
|:-----|:------|
| `fund_全量_20260711_083028.html` | 全市场报告 |
| `fund_搜索_纳斯达克_20260711_083247.html` | 搜索报告 |
| `fund_单只_110011.OF_20260711_083034.html` | 单只基金报告 |
| `fund_类型_ETF_20260711_083530.html` | 类型过滤报告 |

## 报告输出

### 终端输出包含

| 模块 | 内容 |
|:-----|:------|
| 🔍 **基金详情** | 单只查询时显示（名称/代码/类型/费率/管理人/托管人/基准等） |
| 📋 **基金列表** | 结果 ≤ 200 只时显示（代码/名称/类型/费率/状态） |
| 📊 **分类总览** | fund_type 大类 × ETF/LOF/FOF 子类交叉统计 |
| 📈 **规模分布** | 每类基金的总规模（规模 = 份额 × 单位净值，亿元）与规模占比；无规模数据的基金不计入规模统计，覆盖率在报告中提示 |
| 💰 **费率分布** | 管理费+托管费合计，按 7 档分桶展示 |
| 🚩 **状态分布** | L(运作中) / D(已终止/清盘) / I(暂停) |
| 🤖 **AI 数据分析** | 自动生成的市场结构/费率/健康度洞察 |

### 基金类型对照表

| fund_type | 数量级 |
|:----------|:------:|
| 混合型 | ~12,400 |
| 债券型 | ~9,450 |
| 股票型 | ~7,850 |
| 货币市场型 | ~1,200 |
| REITs / 保本型 / 商品型 | ~70-80 |
| 另类投资型 / QDII | ~3-4 |

### 子类标签

| 标签 | 识别方式 | 数量级 |
|:-----|:---------|:------:|
| ETF | 名称含 "ETF" | ~3,970 |
| LOF | 名称含 "LOF" | ~396 |
| FOF | 名称含 "FOF" | ~52 |

### 费率分档

| 范围 | 标签 |
|:-----|:------|
| < 0.25% | 极低 |
| 0.25~0.5% | 低 |
| 0.5~0.75% | 中等偏低 |
| 0.75~1.0% | 中等 |
| 1.0~1.5% | 高 |
| 1.5~2.0% | 很高 |
| > 2.0% | 极高 |

## 工作流

1. **首次使用** → 直接运行，按提示输入账号密码，自动生成全市场报告
2. **搜索基金** → `--search 纳斯达克` 查看 78 只相关基金 + 统计 + 图表
3. **查看单只** → `--symbol 110011.OF` 查看完整信息卡片
4. **类型分析** → `--fund-type ETF` 聚焦特定类别
5. **报告分享** → HTML 文件可直接分享，含 ECharts 图表和 AI 洞察

## 测试

```bash
cd scripts/
export PANDA_DATA_USERNAME="..."
export PANDA_DATA_PASSWORD="..."
python3 test_fund_overview.py
```

真实 API 断言 + 纯本地 mock 断言（规模计算/单位归一化不依赖账号）。

## 限制说明

- **不包含**基金持仓、净值走势、历史收益率等深度分析
- 基金分类基于 PandaAI 数据源的 `fund_type` 字段
- **规模口径**：规模 = 份额 × 单位净值。数据优先级为 `net_asset`（净资产）→ `total_netasset` → `issue_amount × unit_nav` → `issue_amount × p_value`（发行份额×面值，发行规模近似）；无规模字段的基金不计入总规模，报告中会显示覆盖率
- **MOM 基金**：全量数据中未找到 MOM 类型基金
- **合并状态**：API 中 `status` 仅有 L/D/I 三个值，无法单独识别"合并"
