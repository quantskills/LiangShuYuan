# 关联交易审计 (Related Party Transaction Audit)

**简体中文** | [English](README.en.md)

> 使用 PandaData **正式接口** `get_stock_rela_party_trans` 拉取 A 股关联交易公告，
> 按金额（万元→人民币元）与控制关系做风险分级，落地 parquet + 中文看板。

> 项目状态：QUANTSKILLS **社区项目**，未经官方审核 / 认证 / 背书。

<p align="center">
  <img alt="type" src="https://img.shields.io/badge/type-BUILD%20skill-brightgreen">
  <img alt="api" src="https://img.shields.io/badge/API-get__stock__rela__party__trans-ff69b4">
  <img alt="version" src="https://img.shields.io/badge/data-v3-informational">
  <img alt="tests" src="https://img.shields.io/badge/offline%20tests-22%20passing-success">
  <img alt="records" src="https://img.shields.io/badge/生产样本-13921%20行-orange">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-lightgrey">
</p>

---

## 这是什么

上市公司披露的**关联交易**是公司治理与利益输送风险的核心信号。  
本 skill 不再从「重大合同里筛关联标志」（旧 v2 回退，仅百余条），而是直连正式关联交易接口。

| 问题 | 输出 |
|---|---|
| 和谁交易？ | `party_name` + `relation` |
| 是否控制关系？ | `is_control` / `control_relation` |
| 金额多大？ | `amount_wan`（万元）/ `amount_yuan` |
| 要不要盯？ | `risk_level`：high / medium / low |

---

## 处理流水线

```mermaid
flowchart TD
    A["get_stock_rela_party_trans<br/>正式关联交易公告"] --> B["normalize<br/>amount万元 → 人民币元"]
    B --> C{"金额 / 控制关系 / 交易方式"}
    C -->|"≥1亿 或 控制且≥3千万"| H["high"]
    C -->|"≥3千万 / 控制 / 担保授信类"| M["medium"]
    C -->|"其余"| L["low"]
    H --> P["数据库.parquet + HTML"]
    M --> P
    L --> P
```

---

## 两个必须知道的口径陷阱

### ① 金额单位是**万元**，不是元

平安银行 20240123 公告写「人民币 30 亿元」，接口 `amount=300000` → **300000 万元**。  
若按「元」分级，整表风险失真。

### ② 不要再回退重大合同

旧版用 `get_stock_material_contract.is_related_party_transaction=1`，同窗仅约 **154** 条；  
正式接口同窗约 **1.3 万+** 条。v3 **拒绝** `material_contract` mode。

---

## 快速开始

```powershell
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"
cd 开发产物
python scripts/test.py
python scripts/build.py --start 20240101 --end 20250630
python scripts/validate_build.py
```

或：`powershell -ExecutionPolicy Bypass -File .\跑通演示.ps1`

---

## 质量

详见 `开发产物/references/quality_evidence.md`。
