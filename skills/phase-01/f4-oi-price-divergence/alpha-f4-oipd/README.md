# 📈 F4 OI-Price Divergence (OIPD)

**简体中文** | [English](#english)

> 把期货价格变化与持仓量变化的背离，转化为方向信号。价格涨但 OI 降 = 多头撤退偏空；价格跌且 OI 降 = 空头撤退偏多。V4.6 使用 4 路信号 ensemble，并加入 OI 加速度、波动率门控和截面增强。

<p align="center">
  <img alt="type" src="https://img.shields.io/badge/type-factor-blue">
  <img alt="factor_id" src="https://img.shields.io/badge/factor_id-OIPD_daily_5-brightgreen">
  <img alt="symbols" src="https://img.shields.io/badge/symbols-79-orange">
  <img alt="frequency" src="https://img.shields.io/badge/frequency-daily_5-purple">
  <img alt="IC" src="https://img.shields.io/badge/主信号_Ensemble_IC-0.0165-red">
  <img alt="signal_cs" src="https://img.shields.io/badge/signal__cs_IC_(分量)-0.0522-blue">
  <img alt="data" src="https://img.shields.io/badge/data-PandaAI%20futures-ff69b4">
  <img alt="license" src="https://img.shields.io/badge/license-GPLv3-blue">
</p>

---

## 📖 这是什么

`alpha-f4-oipd` 是一个**期货 Alpha 因子 Skill**。输入期货 OHLCV 与 open interest 数据，输出 `OIPD_daily_5`，回答一个问题：

> **"价格和持仓有没有背离？背离方向是否意味着资金在撤退？"**

核心方向规则：

| 场景 | 解释 | 信号 |
|------|------|------|
| 价格上涨 + OI 下降 | 多头撤退，价格上涨缺少持仓确认 | 偏空 |
| 价格下跌 + OI 下降 | 空头撤退，下跌压力减弱 | 偏多 |

因子在基础背离信号上加入 OI 二阶导、波动率门控与截面 OIPD，适合作为多因子模型里的持仓量分歧维度。

---

## ⚡ 因子管线

```mermaid
flowchart LR
    A["📥 OHLCV + Open Interest<br/>daily / 4h"] --> B["🔧 S1 时序背离<br/>price_z vs oi_z"]
    A --> C["🔧 S2 价格动量<br/>撤退状态下反向确认"]
    A --> D["🔧 S3 OI加速度<br/>二阶导捕捉撤退加速"]
    B --> E["⚖️ Ensemble<br/>S1 + S2 + S3"]
    C --> E
    D --> E
    E --> F["🛡️ 波动率门控<br/>signal_vol_gated"]
    F --> G["📊 S4 截面增强<br/>signal_cs"]
    G --> H["📦 OIPD_daily_5<br/>15列生产 parquet"]

    style A fill:#e3f2fd,stroke:#1976d2
    style E fill:#fff3e0,stroke:#ef6c00
    style H fill:#e8f5e9,stroke:#388e3c
```

---

## 🚀 快速开始

```bash
# 计算 daily-5 因子
python3 scripts/factor.py --freq daily --windows 5 --input-parquet daily_bars.parquet --output factor_oipd_v4_6_daily.parquet

# 完整流水线
python3 scripts/factor.py --freq daily --windows 5 --input-parquet daily_bars.parquet
python3 scripts/validate.py --freq daily --windows 5 --input-parquet daily_bars.parquet
python3 scripts/backtest.py --freq daily --windows 5 --input-parquet daily_bars.parquet
python3 scripts/build_parquet.py --input-parquet factor_oipd_v4_6_daily.parquet
```

输入数据需要包含 `date/symbol/open/high/low/close/volume/open_interest`。

---

## 📊 回测摘要

*口径：2020-02 到 2026-06，79 品种，daily window=5，品种内时序 IC + 截面增强诊断*

| 指标 | 值 |
|---|---:|
| 样本区间 | 2020-02-20 → 2026-06-18 |
| 品种数 | 79 |
| 主信号 ensemble IC | +0.0165 |
| p-value | 0.005 |
| MI | 0.038 bits |
| MI 提升 | +1166% vs S1 alone |
| 最强单信号 | signal_cs |
| 最强分量 signal_cs IC | +0.0522 |

<sub>IC 口径：主信号 ensemble IC 使用最终 `factor_value`；`signal_cs IC` 是单分量诊断，不代表主信号表现。</sub>

---

## 📦 生产输出

| 列名 | 类型 | 范围 | 说明 |
|------|------|------|------|
| trade_date | datetime | - | 交易日期 |
| asset_type | str | future | 资产类型 |
| symbol | str | - | 品种代码 |
| factor_id | str | OIPD_daily_5 | 因子标识 |
| factor_name | str | OI背离V4.6-daily-5 | 因子名称 |
| factor_value | float | - | ensemble 原始因子值 |
| score | float | [0, 100] | 标准化评分 |
| rank | int | - | 同日截面排名 |
| signal | float | [-1, 1] | 主方向信号 |
| confidence | float | [0, 1] | 信号置信度 |
| signal_oi_accel | float | [-1, 1] | OI 二阶导信号 |
| signal_vol_gated | float | [-1, 1] | 波动率门控信号 |
| signal_cs | float | [-1, 1] | 截面 OIPD 信号 |

完整 15 列 schema 见 `数据库.parquet`。

---

## 📐 核心约束

| 约束 | 说明 |
|---|---|
| point-in-time | 因子在 t 形成时只能使用 t 及以前数据 |
| forward return | daily 使用 close → next close；4h 使用 close → next open |
| 数据频率 | 4h 若合并 daily OI，OI 变化不是日内 tick |
| 只述不荐 | 输出因子信号与研究诊断，不构成任何投资建议 |

---

## 🗂️ 文件结构

```text
alpha-f4-oipd/
├── SKILL.md
├── README.md
├── LICENSE
├── factor_oipd_v3_5_4h.parquet       ← 因子 sample，factor_id=OIPD_4h_2
├── 数据库.parquet                      ← 生产 15 列 sample
├── scripts/
│   ├── factor.py
│   ├── validate.py
│   ├── backtest.py
│   ├── build_parquet.py
│   └── test.py
└── references/
    └── data_guide.md
```

---

## ⚠️ 免责声明

本仓库仅作因子研究方法论层面的整理，非官方、不隶属任何交易所或数据供应商，不验证任何收益声明，不构成任何投资建议。

---

## 📜 License

GNU General Public License v3.0. See [LICENSE](LICENSE).

---

## 🐼 PandaAI / QUANTSKILLS 社群

<div align="center">
  <img src="https://raw.githubusercontent.com/quantskills/.github/main/profile/assets/pandaai-community-qr.jpg" alt="PandaAI 社群二维码" width="220">
  <br>
  <sub>扫码加入 PandaAI 社群，交流 QUANTSKILLS 技能、因子研究与量化实践。</sub>
</div>

---

<a id="english"></a>

# 📈 F4 OI-Price Divergence (OIPD)

> Convert futures price/open-interest divergence into directional signals. Price up with OI down indicates long liquidation and a bearish bias; price down with OI down indicates short covering and a bullish bias. V4.6 combines four signal families with OI acceleration, volatility gating, and cross-sectional enhancement.

| Metric | Value |
|---|---:|
| factor_id | OIPD_daily_5 |
| factor_name | OI背离V4.6-daily-5 |
| Symbols | 79 |
| Sample | 2020-02-20 to 2026-06-18 |
| Frequency | daily, 5-day window |
| Ensemble IC | +0.0165 |
| Best component | signal_cs IC +0.0522 |
| MI | 0.038 bits |

Applicable as an open-interest dislocation alpha dimension in multi-factor futures models.
