# F11 ENS_DYNAMIC_CONC 数据说明

## 数据来源

席位数据来自 PandaAI 期货会员持仓排名数据，本仓库使用本地缓存：

`data/posi_cache_f12_institutional_concentration/`

默认文件形态：

`rank_{SYMBOL}_{START}_{END}_r20_{HASH}.parquet`

本 skill 默认读取 2024-06-01 至 2026-06-22 的 `r20` 缓存。若缓存缺失，可通过 `--input-posi-file` 指定合并后的 CSV/parquet。

## 字段说明

| 字段 | 类型 | 说明 |
|---|---|---|
| symbol | str | 期货品种代码，统一转大写 |
| trade_date | date/datetime | 交易日期 |
| broker | str | 期货公司/会员席位名称 |
| rank | int | 持仓排名，默认使用前 20 名 |
| long_position | float | 多头持仓量 |
| long_change | float | 多头持仓较上一交易日变化 |
| short_position | float | 空头持仓量 |
| short_change | float | 空头持仓较上一交易日变化 |
| total_position | float | 总持仓，若输入缺失由既有规范化函数补齐 |
| net_position | float | 净持仓，若输入缺失由既有规范化函数补齐 |

## 更新频率

- 原始 PandaAI 席位排名为日频。
- 因子形成时间为当日席位数据可用后。
- 回测严格使用 `T close -> T+20 close`，避免把未来价格纳入因子计算。

## 读取限制

- 本 skill 不直接请求外部网络；默认读取本地 PandaAI 缓存。
- 如果某品种缺少缓存，`factor.py` 会在 stderr 输出 warning，并跳过该品种。
- 输入中合约代码会归一化为字母品种代码，因此生产输出按品种而非具体合约编码落库。

