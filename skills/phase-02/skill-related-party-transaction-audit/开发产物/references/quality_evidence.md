# 质量证据 · skill-related-party-transaction-audit v3

> 正式接口：`get_stock_rela_party_trans`。**非投资建议。**

## 一、口径切换（v2 → v3）

| 项 | v2（旧） | v3（现） |
|---|---|---|
| 数据源 | 重大合同 `is_related_party_transaction=1` | **`get_stock_rela_party_trans`** |
| 样本窗 20240101–20250630 | **154** 条 / 87 股 | **约 1.3 万+** 条 / 4000+ 股 |
| 关联方字段 | `contract_party_b` / `party_b_relation` | `party_name` / `relation` |
| 金额 | 合同 max/min（元） | **万元** → 换算人民币元再分级 |
| 「本公司」自指 | 重大合同噪声 | **不再适用**（正式接口无此标签） |

旧回退把「有关联标志的重大合同」当成全量关联交易，**严重欠覆盖**。

## 二、金额单位陷阱（必须修）

| 案例 | 公告文字 | 源 `amount` | 正确理解 |
|---|---|---|---|
| 000001.SZ 平安银行 @20240123 | 人民币 **30 亿元** | `300000` | **300000 万元** = 30 亿 |

若误把 `300000` 当「元」，会分级成 medium/low，整表失真。

## 三、风险分级参数（人民币元）

| 规则 | 条件 |
|---|---|
| high | 金额≥1亿；或（控制/控股关系 且 金额≥3千万） |
| medium | 金额≥3千万；或 is_control/控股类关系；或担保/借款/财务资助/授信 |
| low | 其余 |

标志：`rela_party_trans` / `amount_ge_100m` / `amount_ge_30m` / `amount_missing` /
`is_control` / `control_relation` / `named_relation` / `credit_like`。

## 四、真机生产（20240101–20250630）

| 指标 | 数值 |
|---|---|
| 记录数 | **13921** |
| 股票数 | **4056** |
| high / medium / low | **6185 / 3973 / 3763** |
| is_control=是 | 1359 |
| control_relation | 5606 |
| amount_missing | 2542 |
| 数据版本 | `related-party-transaction-audit-v3` |
| 接口 | `get_stock_rela_party_trans` |

相对旧重大合同回退（154 条）：覆盖提升约 **90×**。

## 五、已知限制

1. SDK 文档可能标「废弃/未上线」，以服务端实测为准。
2. `amount` 缺失约一成多，走 `amount_missing`，依赖关系/交易方式分级。
3. 多币种未做 FX 折算（绝大多数 CNY）。
4. `relation` 为逗号拼接多标签，用正则抓「控股股东/实际控制人/同一控股/同一母公司」。
5. 无稳定官方 `info_id`，`target_id = symbol::tx_uid`（内容哈希）。

## 六、回归

- `python scripts/test.py`（含万元换算、拒 material_contract、控制关系加码）
- `python scripts/validate_build.py`（禁止旧重大合同字段残留）
