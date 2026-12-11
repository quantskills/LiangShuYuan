---
name: skill-related-party-transaction-audit
description: 当需要审计 A 股关联交易公告、按金额与控制关系做风险分级时使用。正式接口 get_stock_rela_party_trans（金额单位万元）。
tags: [quant, build, related-party, corporate-action]
---

# 关联交易审计 BUILD

## 工具定位

- 类型：监控预警 + 结果型 BUILD
- 解决问题：把关联交易公告标准化为可检索风险表
- **不做**：不判断交易公允性、不给买卖建议

## 数据现实

正式接口 **`get_stock_rela_party_trans`**。  
旧版重大合同回退已废弃（覆盖严重不足）。

## 核心框架

```
get_stock_rela_party_trans
  → normalize（amount 万元 → 人民币元）
  → classify_risk（金额优先 + 控制/担保加码）
  → parquet + HTML
```

### 口径陷阱

1. **金额单位=万元**（30 亿元 → amount=300000）
2. **禁止 material_contract 回退**

## 模块

| 文件 | 职责 |
|---|---|
| datasource.py | 鉴权、拉数、归一化 |
| risk.py | 分级与结果表 |
| render.py | 看板 |
| build.py | run / validate_input / CLI |

## 调用

```powershell
python scripts/test.py
python scripts/build.py --start 20240101 --end 20250630
python scripts/validate_build.py
```
