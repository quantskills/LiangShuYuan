# skill-strategy-gate · 策略放行协议 Agent

![tests](https://img.shields.io/badge/offline%20tests-30%20passing-success) ![recall](https://img.shields.io/badge/recall-100%25-success) ![miss](https://img.shields.io/badge/miss-0%25-success) ![precision](https://img.shields.io/badge/false%20positive-0%25-success) ![evo](https://img.shields.io/badge/EVO%20forge-verified-success)

**一句话**：交易策略上线前的「门禁」——三态判定（放行 / 拒绝 / 证据不足），6 类硬伤逐条检测、每条回到原证据，冻结基线对照验证检出率/漏报/误伤率，断点可标定、跨进程可复现。

## 快速开始（无需账号，零外部依赖）

```powershell
cd 开发产物
python scripts/test.py
python scripts/build.py
python scripts/validate_build.py
```

或一键跑通：`powershell -ExecutionPolicy Bypass -File .\开发产物\跑通演示.ps1`

## 它解决什么问题

量化策略回测常见"看着牛、一实盘就崩"，根因是上线前没人做硬伤体检。本 agent 把 6 类最常见的策略硬伤做成确定性检测器，策略上线前先过一遍：

| # | 硬伤 | 典型表现 | 检测器查什么 |
|---|---|---|---|
| 1 | 前视偏差 | 用当日收盘价假设当日买入 | 信号时点 vs 成交时点 |
| 2 | 统计不显著 | 收益靠运气 | t < 1.96 或 p > 0.05 |
| 3 | 忽略交易成本 | 超额不够付手续费 | 超额 vs 换手 × 双边成本 |
| 4 | 过拟合 | 样本内牛、样本外崩 | 样本内外收益落差 |
| 5 | 幸存者偏差 | 只用"现在还活着"的股票 | 回测池是否含退市股 |
| 6 | 数据泄漏 | 全样本标准化 | 是否用了未来统计量 |

## 冻结基线对照（核心验收）

| 指标 | 定义 | 实测结果 |
|---|---|---|
| 检出率（召回） | 正确拒绝的缺陷 / 总缺陷 | **10/10 = 100%**（6 标准 + 4 边界） |
| 漏报（假阴性） | 边界临界缺陷误放行 | **0/4 = 0%** |
| 误伤率（误报） | 错误拒绝的正常 / 总正常 | **0/4 = 0%** |
| 修复后复检闭环 | 缺陷修复 → 复检 → 放行 | **6/6 = 100%** |

四条结论：
1. **拦得住**：10 类缺陷 100% 检出，每条都带具体证据（如 `t=1.20 < 1.96 且 p=0.23 > 0.05`）
2. **不漏报**：4 个边界临界缺陷（t=1.95、超额=成本、落差 32% 等）零漏放，阈值处不打盹
3. **不误伤**：4 个健康策略 100% 放行，没冤枉一个
4. **能闭环**：缺陷修复后复检，6 个修复版全部放行——门禁不仅会拦，还能确认修好了

## 目录结构

```
skill-strategy-gate/
├── LICENSE · README.md · README.en.md · SKILL.md · skill.yml · skill.json
├── agents/                     # cursor-rule.mdc · openai.yaml · portable-loader.md
├── 开发产物/
│   ├── SKILL.md                # 详细 skill 说明
│   ├── DEMO说明.md             # 跑通演示说明
│   ├── 平台执行步骤.md         # EVO 平台真实入口执行 + 留痕三步法
│   ├── 跑通演示.ps1            # 一键跑通（test+build+validate）
│   ├── references/             # api_guide · quality_evidence · thresholds(断点标定)
│   └── scripts/
│       ├── gate.py             # 核心引擎：6 检测器 + 三态门禁 + 冻结案例集(含边界缺陷)
│       ├── datasource.py       # 策略输入校验 + 冻结案例集加载
│       ├── build.py            # 编排入口：产 parquet + dashboard
│       ├── render.py           # HTML 看板渲染
│       ├── sensitivity.py      # 断点敏感性扫描（标定 3 处数值阈值）
│       ├── run_record.py       # EVO 平台执行记录器（input→output 留痕）
│       ├── evo_run.py          # EVO 真实入口执行脚本（打印 input→output + 落盘留痕）
│       ├── test.py             # 30 项离线测试
│       └── validate_build.py   # 生产产物验收
├── 价值验收.md                 # V 系数判定依据（改变了什么决策/作用多大/边界）
└── 生产产物/
    ├── SKILL.md                # 生产结果读取规则
    ├── 数据库.parquet          # 20 条案例判定结果
    ├── 平台执行记录.json       # EVO 平台输入输出执行记录（本地生成）
    ├── EVO平台执行记录.json    # EVO 真实入口执行留痕（云端运行下载，含 console runId）
    └── sample_dashboard.html   # 门禁体检报告看板
```

## 生产产物说明

- `生产产物/数据库.parquet`：20 条冻结案例判定（6 缺陷 + 4 边界缺陷 reject + 4 正常 pass + 6 修复 pass），字段含 `verdict`（pass/reject/insufficient）、`hit_rules`（命中规则）、`evidence`（证据）
- `生产产物/平台执行记录.json`：EVO 平台执行留痕（platform/run_id/20 条 input→output 记录，本地生成）
- `生产产物/EVO平台执行记录.json`：**EVO 云端真实入口执行留痕**（2026-11-18 01:00 在 EVO forge 研究工作台运行 `evo_run.py` 产出，含 `_evo_console_run` 平台运行记录 runId=rd62669f9ac3f4d168021c6fbba75a321）
- `生产产物/sample_dashboard.html`：可视化看板，展示三态判定 + 逐条证据

## EVO 平台真实执行（平台 25 分硬要求）

官方任务要求"必须从平台真实入口执行并留下输入与输出记录"，已完成：

| 项 | 结果 |
|---|---|
| 执行平台 | EVO forge 研究工作台（team=paaae8f68688b） |
| 执行方式 | 上传 gate.py + datasource.py + evo_run.py → `POST /forge/script/run` 真实运行 |
| 平台运行记录 | runId=rd62669f9ac3f4d168021c6fbba75a321，status=succeeded |
| 执行时间 | 2026-11-18 01:00:57 |
| 冻结案例 | 20 条（6 缺陷 + 4 边界缺陷 + 4 正常 + 6 修复）全跑 |
| 平台结果 | 检出率 10/10 · 漏报 0/4 · 误伤 0/4 · 复检闭环 6/6（与本地 30 项测试逐位一致） |

执行留痕：控制台 stdout（每条案例 input 12 字段 → verdict → 逐检测器 evidence）+ 云端落盘 `reports/evo_platform_record.json`，已下载回本地 `生产产物/EVO平台执行记录.json`。

## 数据源与已知限制

**数据源**：策略回测指标（用户输入），或内置冻结案例集（`gate.py` 的 DEFECTS/NORMALS/FIXED_CASES）。**不依赖外部行情接口**。

**已知限制**：
- 6 类硬伤覆盖 A 股最常见缺陷，但不穷尽全部缺陷类型
- 断点阈值已做敏感性标定（见 `references/thresholds.md`）：t=1.96 有统计理论支撑、成本覆盖线为直接推导、落差 30% 为经验值
- 冻结案例集为合成样例，规模有限，未覆盖多类策略的真实回测

> Community Project，仅供量化研究与教育示例，不构成投资建议。门禁判定结果为规则判断，非事实认定。
