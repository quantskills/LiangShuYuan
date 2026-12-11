# 股权性质分类地图 - 数据接口指南

## 数据来源

| 项目 | 说明 |
|------|------|
| 数据来源 | PandaAI `panda_data` SDK |
| 作业表接口名 | `get_stock_equity_nature` |
| 当前 SDK 实际入口 | `panda_data.readers.market_reference_reader.get_equity_nature` |
| 网关路径 | `/getStockEquityNatureData` |
| 覆盖范围 | A 股全市场（实测约 5500+ 只） |
| 更新频率 | 公司属性变更时更新；本 BUILD 建议每日收盘后刷新生产结果 |

> 说明：第二期作业表写的是 `get_stock_equity_nature`。当前 `panda_data==0.0.12` 顶层未导出同名函数，但 reader 中已实现 `get_equity_nature`，对应同一网关。本 skill 会自动按 `get_stock_equity_nature` → `get_equity_nature` → reader 顺序解析。

## 认证

```powershell
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"
```

```python
import panda_data
panda_data.init_token(username=..., password=...)
```

禁止在代码中硬编码账号密码。

## 调用示例

```python
from panda_data.readers.market_reference_reader import get_equity_nature

# 全市场
df = get_equity_nature()

# 指定股票
df = get_equity_nature(symbol=["000001.SZ", "600000.SH"])
```

## 返回字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `symbol` | str | 股票代码，如 `000001.SZ` |
| `name` | str | 证券简称 |
| `full_name` | str | 公司全称 |
| `company_nature` | str | 股权/企业性质原文 |
| `introduction` | str | 公司简介 |

### 实测 `company_nature` 取值（会随数据更新变化）

- 民营企业
- 地方国有企业
- 中央国有企业
- 公众企业
- 外资企业 / 外资独资 / 中外合资
- 集体企业
- 国有控股 / 国有企业
- 其他 / 其它
- 空值（本 skill 归一为「未知」）

## 本 skill 标准化口径

| 原始性质 | `nature_group` |
|----------|----------------|
| 中央国有企业 / 地方国有企业 / 国有企业 / 国有控股 | 国资 |
| 民营企业 | 民营 |
| 公众企业 | 公众 |
| 外资企业 / 外资独资 | 外资 |
| 中外合资 | 合资 |
| 集体企业 | 集体 |
| 其他 / 其它 / 未知 | 其他 / 未知 |

## 清洗规则

1. `其它` 统一为 `其他`
2. 空值 / None 记为 `未知`
3. `symbol` 主键唯一；重复则验收失败
4. 生产结果写入 `result_json`（合法 JSON）与展开字段，方便 agent 过滤

## 限制与注意

- 需要先 `init_token`
- 该接口为截面属性，不是日频行情；`trade_date` 表示生产结果生成日
- 不要在 agent 查询时重复全市场拉数；请读生产 `数据库.parquet`
