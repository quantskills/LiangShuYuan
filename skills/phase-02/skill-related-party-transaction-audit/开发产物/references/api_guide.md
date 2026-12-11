# API 指南 · related-party-transaction-audit v3

## 正式数据源

| 项 | 说明 |
|---|---|
| **正式接口** | `panda_data.get_stock_rela_party_trans` |
| Reader 等价 | `market_reference_reader.get_stock_rela_party_trans` |
| 签名 | `(symbol=None, start_date=None, end_date=None, fields=None, **kwargs)` |
| **已废弃回退** | ~~`get_stock_material_contract` + `is_related_party_transaction=1`~~ |

> SDK docstring 可能标注「已废弃或未上线」——以服务端实测为准。当前服务端可返回全量关联交易公告。

## 源字段

| 字段 | 含义 | 备注 |
|---|---|---|
| symbol / name / info_date | 股票、简称、公告日 | |
| party_name | 关联方名称 | |
| relation | 关联关系（可多标签逗号拼接） | 如 `控股股东,实际控制人` |
| is_control | 是否控制 | `是` / `否` |
| **amount** | 交易金额 | **单位：万元** |
| currency | 币种 | 多为 CNY |
| trading_method | 交易方式 | 担保/借款/购买资产… |
| pay_type | 支付方式 | |
| pricing_basis | 定价依据 | |
| introduction | 公告摘要 | |
| begin_date / end_date | 起止日 | 可空 |

## 金额口径（关键陷阱）

```
源 amount = 万元
amount_yuan = amount_wan * 10000
分级阈值按人民币元：high≥1亿，medium≥3千万
```

真机核对：平安银行 20240123「交易金额人民币30亿元」→ `amount=300000`（万元）。

## 鉴权

```powershell
$env:PANDA_DATA_USERNAME="..."
$env:PANDA_DATA_PASSWORD="..."
```

禁止硬编码密钥。

## 调用示例

```python
from scripts.build import run

out = run(
    {"start_date": "20240101", "end_date": "20250630"},
    config={"write": True},
)
```

离线：`config={"raw_df": df_native, "mode": "rela_party_trans", "write": False}`。
