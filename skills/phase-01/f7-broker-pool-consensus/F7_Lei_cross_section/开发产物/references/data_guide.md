# F7 主力席位一致性因子数据说明

## 因子目标
利用期货主力席位持仓变化的一致性衡量市场共识程度。头部席位方向越一致，趋势延续概率越高；头部席位方向越分歧，未来收益不确定性越高。

## 数据源
本因子必须使用 PandaAI Data 获取数据。禁止使用手工录入、Excel 复制、来源不明 CSV 或人工维护的临时数据库作为正式输入。

## 行情数据
接口：`panda_data.get_future_daily_post()`

用途：
- 获取主力连续行情
- 获取当日主力合约映射
- 计算未来收益率
- 构建回测收益

主要字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| date | string | 交易日期 |
| close | float | 收盘价 |
| dominant_id | string | 当日主力合约 |
| underlying_symbol | string | 品种代码 |
| exchange | string | 交易所 |
| open_interest | float | 总持仓量 |

## 席位数据
接口：`panda_data.get_future_symbol_posi()`

用途：构造 F7 因子。

主要字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| symbol | string | 合约代码 |
| date | string | 日期 |
| broker_name | string | 席位名称 |
| position_type | string | long / short |
| rank_num | int | 席位排名 |
| change_oi | float | 持仓变化 |
| open_interest | float | 当前持仓 |

## 主力合约处理
1. 下载主力连续行情，使用 `underlying_symbol` 和 `dominant_id` 构建 `dominant_contract_map`。
2. 下载席位数据，保留 Top20 席位。
3. 按 `underlying + date + dominant_contract` 匹配主力合约，只保留当日主力合约对应席位，避免换月污染。

生产输出规则：

```text
symbol = dominant_contract
underlying = 品种代码
```

因此交易 agent 读取 `symbol` 时拿到的是当日可交易主力合约，而不是只拿到品种代码。`underlying` 仅用于聚合、回溯和跨合约换月分析。

## 扩展品种池
默认扩展测试使用 `references/futures_universe_78.csv`，覆盖 78 个品种/指数/国债期货标识。

运行示例：

```bash
python scripts/factor.py --symbols-file references/futures_universe_78.csv --output-dir outputs_78
python scripts/validate.py --panel-file outputs_78/main_factor_panel.csv
python scripts/backtest.py --panel-file outputs_78/main_factor_panel.csv
```

注意事项：
- 部分品种在指定样本期可能尚未上市、流动性不足或没有 Top20 席位数据，最终有效样本数会小于 78。
- 金融期货和商品期货的席位字段覆盖度可能不同；若 PandaAI Data 对金融期货不返回 `get_future_symbol_posi()` 所需字段，harness 会在字段或样本检查中暴露。
- 正式汇报时应同时报告“目标品种数”和“有效品种数”，避免把无数据品种计入因子有效性。

## F7 因子构造
席位投票：

```text
vote_i = sign(change_oi_i) * sqrt(open_interest_i) / rank_i
```

一致性：

```text
F7 = abs(sum(vote_i)) / sum(abs(vote_i))
```

因子值：

```text
factor_value = F7
```

## 收益率计算
未来收益用于验证和回测，不参与因子计算。

```text
Return_{t,h} = Close_{t+h} / Close_t - 1
```

| 字段 | 含义 |
|---|---|
| ret_1d | 未来 1 日收益 |
| ret_5d | 未来 5 日收益 |
| ret_10d | 未来 10 日收益 |

## 缺失与异常处理
- 删除 `change_oi`、`open_interest`、`rank_num`、`dominant_id` 缺失记录。
- 删除 `open_interest <= 0` 的异常记录。
- 不对因子值做 Winsorize，保留原始一致性比例。

## 未来函数控制
因子计算仅允许使用 t 日收盘后可获得数据，禁止使用 t+1 价格、t+1 席位数据、t+1 主力映射、未来公告或未来成交信息。

## 回测口径
- 日频横截面排序
- 5 分组
- 默认检验未来 1 日、5 日、10 日收益

## 信号定义
| signal | 含义 |
|---:|---|
| 1 | Buy |
| 0 | Hold |
| -1 | Sell |

默认规则：`score >= 60` 为 Buy，`score <= 40` 为 Sell，其余为 Hold。

## 数据质量检查
生成生产结果前必须检查：
- 主键唯一：`trade_date + symbol + factor_id`
- 必须字段不为空
- 日期为有效交易日
- `0 <= score <= 100`
- `signal` 仅允许 `-1`、`0`、`1`
- 每次生成必须写入 `data_version`
