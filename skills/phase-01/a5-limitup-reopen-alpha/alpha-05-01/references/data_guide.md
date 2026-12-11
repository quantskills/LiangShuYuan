# 数据口径说明 — alpha-05-01（炸板回封吃货比）

## 1. 数据源

**唯一数据源：PandaAI data（panda_data 库）**

不允许使用本地 csv / 手工导出表 / 第三方爬虫。所有原始数据通过 panda_data 接口实时拉取。

**鉴权**：项目根 `D:\panda\.env` 中 `PANDA_DATA_USERNAME` / `PANDA_DATA_PASSWORD`，由 `factor.py` 顶部 `load_dotenv` 自动加载，调用 `panda_data.init_token(...)` 注入 Token。

## 2. 接口与字段

### 2.1 `panda_data.get_trade_list(date)`
获取**指定日期的在售股票列表**。

| 入参 | 类型 | 说明 |
|---|---|---|
| `date` | str | 紧凑格式 `YYYYMMDD` |
| `exchange` | str | 默认 `"SH"`，本因子隐式使用沪深；如需扩展北交所，需咨询项目工作人员 |

| 出参字段 | 用法 |
|---|---|
| `symbol` | 股票代码（如 `000001.SZ`），用于驱动 daily / min 接口 |
| `date` | 日期 |

### 2.2 `panda_data.get_stock_daily(...)`
获取**A 股日线**（**不复权**口径）。

| 入参 | 用法 |
|---|---|
| `symbol` | trade_list 返回的 `symbol` 数组 |
| `start_date` / `end_date` | 单日因子两者相同 |
| `fields` | 仅取 `["close", "limit_up", "amount"]`，节省传输 |

| 出参字段 | 用法 |
|---|---|
| `close` | **当日收盘价**，与 `limit_up` 容差比较判定涨停 |
| `limit_up` | **当日涨停价**，由 panda_data 给出，无需自行用 `pre_close × 1.10/1.20/1.30` 反推 |
| `amount` | **日成交额**（元），作为吃货比的分母 |

> **重要**：本因子使用 **`get_stock_daily`（不复权）**，不使用 `get_stock_daily_pre`（前复权）/ `get_stock_daily_post`（后复权）。原因：涨停价判定必须与官方原始价格一致，复权后价格序列与 `limit_up` 不在同一坐标系。

### 2.3 `panda_data.get_stock_min(...)`
获取**A 股 1 分钟线**。

| 入参 | 用法 |
|---|---|
| `symbol` | trade_list 返回的 `symbol` 数组 |
| `start_date` / `end_date` | 单日因子两者相同 |
| `fields` | 取 `["symbol", "date", "datetime", "close", "amount"]` |
| `frequency` | **固定 `"1m"`**；本因子的 `break_bars` 单位与频率绑定，不可改 |
| `time_zone` | 不设；交易日所有分钟线（含集合竞价段）都参与扫描 |

| 出参字段 | 用法 |
|---|---|
| `datetime` | 分钟时间戳，用于按 `(ts_code, datetime)` 升序排序 |
| `close` | 分钟收盘价，与 `limit_up` 容差比较 |
| `amount` | 分钟成交额，回封后段累加为分子 |

## 3. 字段重命名约定

panda_data 原生字段 → 框架字段：

| panda_data | 框架内 |
|---|---|
| `symbol` | `ts_code` |
| `date` | `trade_date`（同时格式化为 `YYYY-MM-DD`） |

`datetime` / `close` / `amount` / `limit_up` 字段名保持不变。

## 4. 涨停判定口径

**唯一容差比较**：
```python
def _is_limit_up(close, limit_up, tol=1e-3):
    return abs(close - limit_up) < tol
```
全脚本禁用 `close == limit_up` 直接比较，避免浮点（如 `9.9999999...`）误判。

## 5. 停牌 / 缺数据 / 接口失败处理

| 情况 | 处理 |
|---|---|
| 当日 `trade_list` 为空 | `ValueError`，因子无法生产 |
| 当日 `daily` 为空 | `ValueError` |
| 当日 `minute` 为空 | `ValueError` |
| 单只股票分钟线缺失 | 跳过该股票（`continue`），不影响其余 |
| `limit_up` 为 NaN | `validate_input` 报错，必须修复数据再跑 |
| 停牌股票（`trade_status != 0`） | trade_list 中已剔除，不需自行处理；如需更严，可在 daily 拉取后按 `trade_status` 二次过滤 |
| 当日无涨停股票 | `ValueError`（不应在生产日触发，触发即数据异常） |
| 当日无炸板回封股票 | `ValueError`（属于正常现象，但单日因子表为空，生产侧需要兜底） |

## 6. 交易日历

panda_data 的 `get_trade_list(date=...)` 已内嵌交易日历：非交易日返回空。生产调度只需对 `date` 做日历对齐，不必在因子内重复实现日历。

## 7. 频率与时区

- **频率**：日线 + 1min 分钟线
- **时区**：交易所时区（GMT+8），panda_data 返回的 `datetime` 已经是本地时间，无需转换

## 8. 不明确口径的处理流程

如遇下列任一不确定项，**先咨询项目工作人员**，不擅自决定：

- 涨停板规则（创业板 / 科创板 20% 限制是否需要差异化处理）
- 北交所 / 港股 / 退市整理期股票是否纳入
- 集合竞价段（09:15 ~ 09:25 / 14:57 ~ 15:00）的分钟线是否参与扫描
- 一字板炸板的边界情形
