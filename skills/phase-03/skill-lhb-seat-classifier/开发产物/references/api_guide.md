# 龙虎榜席位性质识别 + 策略回测 —— 数据接口与字段说明

## 数据来源

正式生产使用 PandaData（`panda_data` ≥ 0.0.9，默认网关 `http://pandadata.pandaaiquant.com`）。

| 接口 | 用途 | 本 skill 中的角色 |
|---|---|---|
| `get_lhb_detail` | 龙虎榜买卖席位明细（`side=buy/sell`，可全市场 `symbol=None`） | 席位识别输入 + 净额聚合 |
| `get_lhb_list` | 龙虎榜异动股列表 | 上榜标的/原因/金额（可选） |
| `get_stock_daily` | 日线行情 | 计算未来收益（回测用） |

## 凭证（环境变量）

```powershell
$env:PANDA_DATA_USERNAME="你的账号"   # 兼容 PANDA_USERNAME
$env:PANDA_DATA_PASSWORD="你的密码"   # 兼容 PANDA_PASSWORD
# 可选：$env:PANDA_DATA_BASE_URL=...   # 覆盖默认网关
# 可选：$env:LHB_SEAT_OVERRIDE=/path/seats.json   # 席位身份外部覆盖
```

禁止在代码中硬编码账号密码。

## 接口字段口径（真机实测）

### get_lhb_detail（席位明细）

| 字段 | 含义 |
|---|---|
| symbol / date | 标的 / 龙虎榜日期 |
| agency | 营业部名称（**席位识别输入**） |
| b_value / s_value | 买入 / 卖出金额 |
| rank | 龙虎榜排名 |
| reason | 上榜原因文字 |
| side | buy / sell |
| type | 上榜类型代码（如 `L0007`=跌幅偏离、`G0007`=涨幅偏离） |

> ⚠️ 实测：全市场 `symbol=None` **一次拉跨月会断流**（`IncompleteRead`，读到 ~3.9MB 中断）。
> 必须**按月分批**拉取。单月全市场买方 ~4500 行、卖方 ~4500 行。

### get_stock_daily（日线行情）

| 字段 | 含义 |
|---|---|
| symbol / date | 标的 / 日期 |
| open / high / low / close | 开/高/低/收 |
| pre_close / limit_up / limit_down | 昨收 / 涨停价 / 跌停价 |
| volume / amount / name / trade_status | 量 / 额 / 名 / 停牌标志 |

> 回测收益口径：`ret_h = close(t+h)/close(t) - 1`，t 为龙虎榜日收盘。
> 不除 100（PandaData close 已是元）。

## 席位身份库口径（`seat_identify.py`）

```text
匹配优先级：北向 > 机构 > 著名游资库(最长子串) > 量化 > 普通
北向：agency 含 "沪股通专用"/"深股通专用"/...
机构：agency 含 "机构专用"
著名游资：SEAT_LIBRARY 子串匹配（~44 条，含具体身份 + S/A/B 量级）
量化：华鑫上海分公司 / 国君总部 / 中信总部
普通：未命中
```

外部覆盖 `LHB_SEAT_OVERRIDE` 优先于内置库。

## 个股聚合口径（`signal_logic.py`）

```text
inst_net     = Σ(机构 b_value) - Σ(机构 s_value)
hotmoney_net = Σ(著名游资 b_value) - Σ(著名游资 s_value)
north_net    = Σ(北向 b_value) - Σ(北向 s_value)
quant_net    = Σ(量化 b_value) - Σ(量化 s_value)
net_buy      = Σ(全部 b_value) - Σ(全部 s_value)

signal_type：
  机构净买        inst_net > 0 且 hotmoney_net <= 0
  游资净买        hotmoney_net > 0 且 inst_net <= 0
  机构+游资共振   inst_net > 0 且 hotmoney_net > 0
  无信号          其余
```

## 回测口径（`backtest.py`）

```text
分组：机构净买 / 游资净买 / 机构+游资共振 / 无信号 / 全榜基准
指标：T+1/5/10/20 平均收益、胜率、t 值
超额：各组收益 - 全榜基准收益
IC：Spearman 秩相关（因子值 inst_net/hotmoney_net/net_buy vs 未来收益），纯 numpy 实现
```

## 异常处理

- 输入为空 / 缺 `symbol`+`agency` → 抛明确 `ValueError`
- 当日无龙虎榜 → 返回空表（事件型，正常现象）
- 单月拉取失败 → 记录 warn 并继续下一个月
- 行情拉取失败 → 回测优雅降级，主流程不中断

## 流量管理

- 龙虎榜是事件型，单日数据小（买+卖两次请求 ~秒级）
- 按月分批拉取，遇配额/服务异常（`500009` 流量超限 / `200103` 权限 / `504` 超时）中断并提示
