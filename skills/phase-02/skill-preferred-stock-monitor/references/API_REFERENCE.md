# PandaAI 优先股 API 参考

> 数据源：[PandaAI](https://www.pandaaiquant.com) — `panda_data` Python SDK
> SDK 模块：`panda_data.readers.market_reference_reader`（简称 `rr`）
> 认证模块：`panda_data.readers.init_token`

---

## 认证

### `init_token(username, password)`

登录获取 token，所有 API 调用前需先调用此接口。

**入参：**

| 字段 | 类型 | 必填 | 描述 |
|------|------|------|------|
| username | str | 是 | PandaAI 账号（手机号，含国家码如 861xxx） |
| password | str | 是 | 密码 |

**返回：** `str` — token

**示例：**

```python
from panda_data.readers.init_token import init_token
token = init_token(username="8613800138000", password="your_password")
```

---

## 1. 优先股基本资料

### `get_stock_preferred_detail()`

获取全市场优先股的基本信息，包含发行条款、进度、规模等 **52 个字段**。

**入参：**

| 字段 | 类型 | 必填 | 描述 |
|------|------|------|------|
| symbol | Optional[Union[str, List[str]]] | 否 | 优先股代码，不传则查全部 |

**关键响应字段：**

| 字段 | 类型 | 描述 |
|------|------|------|
| symbol | string | 优先股代码（如 140001.SZ / 360001.SH） |
| name | string | 优先股名称（如"宁行优01"） |
| exchange | string | 交易所代码（SH/SZ） |
| face_value | int | 面值（通常为 100） |
| dividend_yield | float | 票面股息率（%） |
| dividend_yield_type | string | 股息率类型代码 |
| dividend_yield_description | string | 股息率详细说明 |
| is_accumulated | int | 是否累积股息（0=非累积，1=累积） |
| is_convertible | int | 是否可转股（1=可转股） |
| is_forced_conversion | int | 是否含强制转股条款 |
| forced_conversion_price | float | 强制转股价格 |
| plan_progress | string | 计划进度（方案实施/股东大会通过/停止实施/证监会批准） |
| actual_issue_volume | float | 实际发行数量（万股） |
| actual_raising_amount | float | 实际募集资金（万元） |
| max_planned_raising | int | 计划最大募集资金（万元） |
| listed_date | string | 上市日期（YYYYMMDD） |
| first_interest_date | string | 首个计息起始日 |

> 完整响应含 52 个字段，涵盖发行条款、日期安排、募集资金明细等。

**示例：**

```python
from panda_data.readers import market_reference_reader as rr

# 查全部
df = rr.get_stock_preferred_detail()

# 查单只
df = rr.get_stock_preferred_detail(symbol=["140001.SZ"])
```

---

## 2. 优先股配售结果

### `get_stock_preferred_placement()`

获取优先股的配售对象、类型、认购金额等信息。

**入参：**

| 字段 | 类型 | 必填 | 描述 |
|------|------|------|------|
| symbol | Optional[Union[str, List[str]]] | 否 | 优先股代码 |
| start_date | Optional[str] | 否 | 开始日期，YYYYMMDD |
| end_date | Optional[str] | 否 | 结束日期，YYYYMMDD |
| fields | Optional[Union[str, List[str]]] | 否 | 返回字段列表 |

**响应字段：**

| 字段 | 类型 | 描述 |
|------|------|------|
| symbol | string | 优先股代码 |
| exchange | string | 交易所 |
| issuer_target | string | 认购方名称 |
| target_type | string | 认购方类型（基金管理公司/信托公司/资产管理公司等） |
| subscription_volume | float | 认购数量（万股） |
| subscription_amount | int | 认购金额（万元） |
| is_related_party | int | 是否关联方（0=否，1=是） |
| has_recent_related_transaction | int | 是否有近期关联交易（0=否，1=是） |

**示例：**

```python
df = rr.get_stock_preferred_placement(symbol=["140001.SZ"])
```

---

## 3. 优先股评级情况

### `get_stock_preferred_rating()`

获取优先股自身的评级记录。

**入参：**

| 字段 | 类型 | 必填 | 描述 |
|------|------|------|------|
| symbol | Optional[Union[str, List[str]]] | 否 | 优先股代码 |
| start_date | Optional[str] | 否 | 开始日期，YYYYMMDD |
| end_date | Optional[str] | 否 | 结束日期，YYYYMMDD |
| fields | Optional[Union[str, List[str]]] | 否 | 返回字段列表 |

**示例：**

```python
df = rr.get_stock_preferred_rating(
    symbol=["140001.SZ"],
    start_date="20250101",
    end_date="20260711",
)
```

---

## 4. 优先股股本数据

### `get_stock_preferred_shares()`

获取优先股的股本变动记录（赎回、回购等）。

**入参：**

| 字段 | 类型 | 必填 | 描述 |
|------|------|------|------|
| symbol | Optional[Union[str, List[str]]] | 否 | 优先股代码 |
| start_date | Optional[str] | 否 | 开始日期，YYYYMMDD |
| end_date | Optional[str] | 否 | 结束日期，YYYYMMDD |
| fields | Optional[Union[str, List[str]]] | 否 | 返回字段列表 |

**示例：**

```python
df = rr.get_stock_preferred_shares(
    symbol=["140001.SZ"],
    start_date="20250101",
    end_date="20260711",
)
```

---

## 5. 优先股大宗成交统计

### `get_stock_preferred_trading()`

获取优先股的大宗交易记录（成交价、量、买卖方营业部）。

**入参：**

| 字段 | 类型 | 必填 | 描述 |
|------|------|------|------|
| symbol | Optional[Union[str, List[str]]] | 否 | 优先股代码 |
| start_date | Optional[str] | 否 | 开始日期，YYYYMMDD |
| end_date | Optional[str] | 否 | 结束日期，YYYYMMDD |
| fields | Optional[Union[str, List[str]]] | 否 | 返回字段列表 |

**响应字段：**

| 字段 | 类型 | 描述 |
|------|------|------|
| symbol | string | 优先股代码 |
| date | string | 成交日期（YYYYMMDD） |
| exchange | string | 交易所 |
| price | float | 成交价格 |
| volume | int | 成交量（股） |
| amount | int | 成交金额（元） |
| buyer_department | string | 买方营业部 |
| seller_department | string | 卖方营业部 |

**示例：**

```python
df = rr.get_stock_preferred_trading(
    symbol=["140001.SZ"],
    start_date="20250101",
    end_date="20260711",
)
```

---

## 6. 优先股分红数据

### `get_stock_preferred_dividend()`

获取优先股的历史分红除权记录，含股息率、税前/税后股息、分红总额。

**入参：**

| 字段 | 类型 | 必填 | 描述 |
|------|------|------|------|
| symbol | Optional[Union[str, List[str]]] | 否 | 优先股代码 |
| start_date | Optional[str] | 否 | 开始日期，YYYYMMDD |
| end_date | Optional[str] | 否 | 结束日期，YYYYMMDD |
| fields | Optional[Union[str, List[str]]] | 否 | 返回字段列表 |

**响应字段（18 列）：**

| 字段 | 类型 | 描述 |
|------|------|------|
| symbol | string | 优先股代码 |
| exchange | string | 交易所 |
| dividend_date | string | 除权除息日（YYYYMMDD） |
| ex_date | string | 除息日 |
| record_date | string | 股权登记日 |
| payment_date | string | 派息日 |
| coupon_dividend_rate | float | 票面股息率（%） |
| dividend_pre_tax | float | 税前每股股息（元） |
| dividend_after_tax | float | 税后每股股息（元） |
| total_dividend_amount | float | 分红总额（万元） |

**示例：**

```python
df = rr.get_stock_preferred_dividend(
    symbol=["140001.SZ"],
    start_date="20250101",
    end_date="20260711",
)
```

---

## 7. 发行主体信用评级

### `get_stock_issuer_credit_rating()`

获取优先股发行主体的信用评级（AAA/AA+/AA- 等）。

**入参：**

| 字段 | 类型 | 必填 | 描述 |
|------|------|------|------|
| symbol | Optional[Union[str, List[str]]] | 否 | 优先股代码 |
| start_date | Optional[str] | 否 | 开始日期，YYYYMMDD |
| end_date | Optional[str] | 否 | 结束日期，YYYYMMDD |
| fields | Optional[Union[str, List[str]]] | 否 | 返回字段列表 |

**示例：**

```python
df = rr.get_stock_issuer_credit_rating(
    symbol=["140001.SZ"],
    start_date="20250101",
    end_date="20260711",
)
```

---

## 数据说明

- **覆盖范围**：全市场 ~73 只优先股（已发行 55 只 + 计划中 18 只）
- **面值**：统一 100 元
- **股息率范围**：3.02% ~ 7.50%
- **发行主体**：以银行为绝对主力（中行、农行、工行、兴业、光大等）
- **命名规则**：`[主体简称]优[序号]`，如 宁行优01、农行优1、宁行优02
- **代码规则**：深交所 `140xxx.SZ`，上交所 `360xxx.SH`

## 注意事项

1. 以上 API 均通过 `panda_data.readers.market_reference_reader` 模块调用
2. 部分接口在查询时间范围内可能无变动记录，返回空 DataFrame（CLI 会打印告警）
3. 首次使用需通过交互式登录或环境变量（`PANDA_DATA_USERNAME` / `PANDA_DATA_PASSWORD`）认证
4. 所有日期参数格式统一为 `YYYYMMDD`

## 分析口径（skill 内部实现）

- **DDM 估值**：每股分红（元）＝ `total_dividend_amount`(万元) / `actual_issue_volume`(万股)；DDM 股息率 ＝ 每股分红 / `face_value`；内在价值 ＝ 每股分红 / 要求回报率（默认 6%，`DDM_REQUIRED_RETURN` 可覆盖）
- **累积/非累积**：`is_accumulated`＝1 为累积优先股（拖欠股息需补付）
- **AT1 转股**：`is_convertible` 识别可转股；`is_forced_conversion`＋`forced_conversion_price` 计算潜在转股股数（万股）＝ `actual_issue_volume` × `face_value` / `forced_conversion_price`
- **单位约定**：`actual_issue_volume` 万股、`actual_raising_amount`/`total_dividend_amount` 万元
