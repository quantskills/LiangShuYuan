# 🏗️ F11 Seat Concentration + Incremental Ensemble

**简体中文** | [English](#english)

> 把期货席位持仓排名数据，转化为可交易的方向信号。席位集中度越高 = 反转压力越大；净持仓增量持续同向 = 动量确认。两者动态加权，输出品种内时序 alpha。

<p align="center">
  <img alt="type" src="https://img.shields.io/badge/type-factor-blue">
  <img alt="factor_id" src="https://img.shields.io/badge/factor_id-F11_SEAT_ENSEMBLE_20d-brightgreen">
  <img alt="symbols" src="https://img.shields.io/badge/symbols-52-orange">
  <img alt="frequency" src="https://img.shields.io/badge/frequency-daily_20d-purple">
  <img alt="IC" src="https://img.shields.io/badge/IC-0.022-red">
  <img alt="Sharpe" src="https://img.shields.io/badge/Sharpe-0.339-blue">
  <img alt="data" src="https://img.shields.io/badge/data-PandAI%20seat%20rankings-ff69b4">
  <img alt="license" src="https://img.shields.io/badge/license-GPLv3-blue">
</p>

---

## 📖 这是什么

`alpha-f11-seat-ensemble` 是一个**期货 Alpha 因子 Skill**。输入期货交易所每日席位持仓排名数据（前 20 名会员的多空持仓及变化），输出一个品种内时序信号 `F11_SEAT_ENSEMBLE_20d`，回答一个问题：

> **"主力席位在控盘吗？方向对不对？能不能跟？"**

它整合了两条互补逻辑：

| 组件 | 逻辑 | 信号含义 |
|------|------|---------|
| **V3 反转** | 席位集中度水平越高 → 反转压力越大 | 高集中 = 拥挤 = 危险 |
| **INC 动量** | 前 5 席位净持仓变化持续同向 → 趋势确认 | 资金在持续流入/流出 |

两组件通过 `control_quality` + `dominant_cr5` 驱动动态加权，在集中度高时多配反转，集中度低时多配动量。

---

## ⚡ 因子管线

```mermaid
flowchart LR
    A["📥 席位排名数据<br/>long/short/chg × top-20"] --> B["🔧 F11 V3 反转<br/>集中度水平 → 控盘评分"]
    A --> C["🔧 F11 INC 动量<br/>净持仓变化率 → 趋势信号"]
    B --> D["⚖️ 动态加权<br/>control_quality + cr5 → 权重"]
    C --> D
    D --> E["📊 F11_SEAT_ENSEMBLE_20d<br/>signal ∈ [-1,1], confidence ∈ [0,1]"]
    E --> F["📦 生产数据库<br/>15 列标准 parquet"]

    style A fill:#e3f2fd,stroke:#1976d2
    style D fill:#fff3e0,stroke:#ef6c00
    style F fill:#e8f5e9,stroke:#388e3c
```

---

## 🚀 快速开始

```bash
# 传入席位排名数据
python3 scripts/factor.py --input-posi-file /path/to/position_data.parquet

# 完整流水线
python3 scripts/factor.py --input-posi-file posi.parquet
python3 scripts/validate.py
python3 scripts/backtest.py
python3 scripts/build_parquet.py
```

输入数据来源：PandAI/PandaAI `get_future_netposi_rank()` 或交易所公布的会员持仓排名。必须包含每日前 N 名席位的多空持仓及变化，最小字段为 `symbol/trade_date/rank/broker/long_position/long_change/short_position/short_change`；CSV 和 parquet 均可。

---

## 📊 回测摘要

*口径：T close → T+20 close，品种内时序 IC，等权诊断组合，未扣费*

| 指标 | 值 |
|---|---:|
| 样本区间 | 2024-06-03 → 2026-06-17 |
| 品种数 | 52 |
| IC | 0.022 |
| RankIC | 0.018 |
| Sharpe | 0.339 |
| WinRate | 48.3% |
| 正 IC 品种占比 | 55.8% |

---

## 🔬 研究边界

早期单一集中度版本在旧样本中未显示稳定增量信息：在控制 `CR5`、`HHI`、波动率、动量、量比和基差代理后，正交残差 RankIC 不显著。

当前 `F11_SEAT_ENSEMBLE_20d` 使用集中度反转与净持仓增量动量的动态组合，README 中的 `IC=0.022`、`Sharpe=0.339` 反映该组合在当前样本内的诊断表现。若用于多因子生产，应重新执行控制变量后的残差 IC、分组回归与稳健性检验。

---

## 📦 生产输出

| 列名 | 类型 | 范围 | 说明 |
|------|------|------|------|
| trade_date | datetime | — | 交易日期 |
| symbol | str | — | 品种代码 |
| factor_id | str | F11_SEAT_ENSEMBLE_20d | 因子标识 |
| factor_value | float | — | 原始因子值 |
| score | float | [0, 100] | 标准化评分 |
| signal | float | [-1, 1] | 方向信号 |
| confidence | float | [0, 1] | 信号置信度 |

完整 15 列 schema 见 `数据库.parquet`。

---

## 📐 核心约束

| 约束 | 说明 |
|---|---|
| 品种内时序 | 不做横截面排序，不产出 `rank`/`signal_cs` |
| 只述不荐 | 输出因子信号与研究诊断，不构成任何投资建议 |
| 数据输入 | 需要完整席位排名数据输入，不捆绑数据拉取逻辑 |

---

## 📚 外部参考

- 华泰期货：《国债期货席位风格分化下的信号重构》
- 兴证期货：《基于期货持仓表的量化策略》
- 华泰期货：《商品成交持仓排名因子》

---

## 🗂️ 文件结构

```text
alpha-f11-seat-ensemble/
├── SKILL.md
├── README.md
├── LICENSE
├── factor_f11_seat_ensemble_20d.parquet    ← 因子 sample
├── 数据库.parquet                           ← 生产 15 列 sample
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

# 🏗️ F11 Seat Concentration + Incremental Ensemble

> Transform futures seat-level position ranking data into directional trading signals. High seat concentration = reversal pressure; persistent net position change = momentum confirmation. Dynamic concentration-driven weighting produces per-symbol time-series alpha.

| Metric | Value |
|---|---:|
| factor_id | F11_SEAT_ENSEMBLE_20d |
| Symbols | 52 |
| Frequency | daily, 20d window |
| IC | 0.022 |
| Sharpe | 0.339 |
| Win Rate | 48.3% |

Applicable as a microstructure alpha dimension in multi-factor models when complete seat-ranking data is available.
