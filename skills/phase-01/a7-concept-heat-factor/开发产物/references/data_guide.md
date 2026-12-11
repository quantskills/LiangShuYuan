# Alpha-A7 数据指南

## 1. 数据源

### 主数据源
| 项目 | 说明 |
|---|---|
| 数据拉取库 | **panda_data** v0.0.9 |
| 安装方式 | `pip install panda_data -i https://pypi.tuna.tsinghua.edu.cn/simple` |
| 认证方式 | `panda_data.init_token(username="86手机号", password="密码")` |
| 凭证管理 | 项目 `.env` 文件（不提交到 Git） |

### 使用接口

| 接口 | 用途 | 关键参数 |
|---|---|---|
| `panda_data.get_market_data()` | 日频行情（OHLC + volume + amount） | `type='stock', st=False` |
| `panda_data.get_industry_constituents()` | 申万一级行业历史成分 | 返回 l1_code, l1_name, in_date, out_date |

## 2. 数据字段

### get_market_data 返回字段（与 alpha-001 一致）
| 字段名 | 类型 | 说明 |
|---|---|---|
| `symbol` | str | 股票代码（如 000001.SZ） |
| `date` | str | 交易日期 YYYYMMDD |
| `close` | float | 收盘价 |
| `volume` | int64 | 成交量（股） |
| `amount` | float | 成交额（元） |
| `trade_status` | int | 交易状态（0=正常） |

### get_industry_constituents 返回字段
| 字段名 | 类型 | 说明 |
|---|---|---|
| `stock_symbol` | str | 股票代码 |
| `l1_code` | str | 申万一级行业代码（如 801780） |
| `l1_name` | str | 申万一级行业名称（如 银行） |
| `in_date` | str | 纳入该行业的日期 |
| `out_date` | str/None | 移出该行业的日期（None=当前仍在） |

## 3. 行业映射方式

### Point-in-Time 映射
使用 `merge_asof` 按 `ts_code` 分组，对每个 `trade_date` 找到满足条件的行业记录：
- `in_date ≤ trade_date`
- `out_date is None` 或 `out_date > trade_date`

这确保在 t 日因子计算时只用到了 t 日已知的行业分类，避免未来函数。

### 行业覆盖
- 申万一级行业约 31 个（银行、非银金融、电子、医药生物等）
- 成分股覆盖约 5300 只 A 股标的

### 概念/题材说明
题材概念数据（如 ChatGPT、低空经济等）的可得性有限，本因子使用**申万一级行业级别**作为概念热度的可行口径。同一申万一级行业内的股票共享行业热度分。

## 4. 成交额处理
- 优先使用 `get_market_data` 返回的 `amount` 字段
- 若接口不返回 amount（实际测试中 v0.0.9 返回），则用 `close × volume` 近似

## 5. 数据清洗口径

| 项目 | 处理方式 |
|---|---|
| **交易状态** | 仅保留 `trade_status == 0`（正常交易） |
| **ST 处理** | 调用时设置 `st=False` 剔除 ST |
| **停牌处理** | `volume == 0` 或 `trade_status != 0` 的记录自动排除 |
| **行业成分** | 行业成分股数 < 5 的行业当日不参与排名 |
| **缺失值** | `close <= 0` 的记录剔除；行业映射失败的记录剔除 |
| **滚动窗口** | 20 日滚动窗口至少需要 15 个有效数据点 |

## 6. 版本追溯
每次因子计算记录：
- `data_version`: 格式 `YYYYMMDD_HHMMSS`
- `update_time`: ISO 8601 格式
