# 数据口径说明 — alpha-05-02（炸板回封速度）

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
| `exchange` | str | 默认 `"SH"` |

| 出参字段 | 用法 |
|---|---|
| `symbol` | 股票代码 |
| `date` | 日期 |

### 2.2 `panda_data.get_stock_daily(...)`
获取**A 股日线**（**不复权**）。

| 入参 | 用法 |
|---|---|
| `symbol` | trade_list 返回的 `symbol` 数组 |
| `start_date` / `end_date` | 单日因子两者相同 |
| `fields` | `["close", "limit_up", "amount"]` |

| 出参字段 | A0502 用途 |
|---|---|
| `close` | 与 `limit_up` 容差比较判定涨停板股票池 |
| `limit_up` | 涨停价 |
| `amount` | 日成交额。**A0502 当前实现里 amount 仅用于校验非零、未参与因子值计算**，但 schema 与 A0501 对齐保持复用 |

> **重要**：使用**不复权**口径，复权价格与 `limit_up` 不在同一坐标系。

### 2.3 `panda_data.get_stock_min(...)`
获取 **1 分钟线**。

| 入参 | 用法 |
|---|---|
| `symbol` | trade_list 数组 |
| `frequency` | **固定 `"1m"`**；A0502 的 `break_bars` 单位 = K 线根数 = 分钟数，依赖此频率 |
| `fields` | `["symbol", "date", "datetime", "close", "amount"]` |

| 出参字段 | A0502 用途 |
|---|---|
| `datetime` | 分钟时间戳，用于排序与下标定位 |
| `close` | 与 `limit_up` 容差比较，扫描涨停 / 非涨停切换 |
| `amount` | schema 完整性需要；A0502 因子值不依赖 |

## 3. 字段重命名约定

| panda_data | 框架内 |
|---|---|
| `symbol` | `ts_code` |
| `date` | `trade_date`（YYYY-MM-DD） |

## 4. 涨停判定口径

**唯一容差比较**：
```python
def _is_limit_up(close, limit_up, tol=1e-3):
    return abs(close - limit_up) < tol
```
全脚本禁用 `close == limit_up`。

## 5. 停牌 / 缺数据 / 接口失败处理

| 情况 | 处理 |
|---|---|
| 当日 `trade_list` 为空 | `ValueError` |
| 当日 `daily` / `minute` 为空 | `ValueError` |
| 单只股票分钟线缺失 | 跳过该股票 |
| `limit_up` 为 NaN | `validate_input` 报错 |
| 停牌股票 | trade_list 已剔除 |
| 当日无炸板回封股票 | `ValueError`，单日因子表为空，生产侧需兜底 |

## 6. 交易日历

panda_data 的 `get_trade_list` 已内嵌交易日历，非交易日返回空。

## 7. 频率与时区

- **频率**：日线 + **1min** 分钟线（**频率不可改**——A0502 的 `break_bars` 单位绑定 1min 频率）
- **时区**：交易所时区（GMT+8）

## 8. 不明确口径的处理流程

如遇下列任一不确定项，**先咨询项目工作人员**：

- 创业板 / 科创板 20% 涨停限制是否需要差异化处理
- 北交所 / 港股 / 退市整理期股票是否纳入
- 集合竞价段分钟线是否参与扫描
- 一字板炸板的边界情形
