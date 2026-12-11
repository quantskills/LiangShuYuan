# PandaAI 基金 API 参考

## 数据源

本 skill 使用的所有数据来自 PandaAI 数据服务的 Java 后端 API。

| 项目 | 值 |
|:----|:----|
| 基 URL | `http://pandadata.pandaaiquant.com` |
| 登录端点 | `/pandaData/getAbnormalData`（POST） |
| SDK | `panda_data` v0.0.9（pip 包） |

## 认证

```python
import panda_data
token = panda_data.init_token(
    username="你的账号",
    password="你的密码",
    base_url="http://pandadata.pandaaiquant.com",
)
```

认证方式：用户名 + MD5(密码) → 返回 JWT token。

## API 接口

### GET /fund/getAllFunds

全量基金数据查询。

**入参：**
```json
{"token": "JWT token"}
```

**出参（DataFrame 列）：**

| 列名 | 类型 | 说明 |
|:-----|:-----|:------|
| `symbol` | str | 基金代码（如 `000001.OF`） |
| `name` | str | 基金名称 |
| `fund_type` | str | 基金类型（混合型/债券型/股票型/货币市场型/REITs/保本型/商品型/另类投资型/QDII） |
| `invest_type` | str | 投资类型（被动指数型/灵活配置型/货币型/债券型等） |
| `m_fee` | float | 管理费率（%） |
| `c_fee` | float | 托管费率（%） |
| `status` | str | 状态码（L=运作中, D=已终止/清盘, I=暂停/未成立） |
| `management` | str | 基金管理人 |
| `custodian` | str | 基金托管人 |
| `trustee` | str | 基金受托人 |
| `type` | str | 运作方式（契约型开放式/契约型封闭式） |
| `benchmark` | str | 业绩比较基准 |
| `found_date` | str | 成立日期（YYYYMMDD） |
| `issue_date` | str | 发行日期 |
| `issue_amount` | str | 发行份额 |
| `market` | str | 交易市场 |
| `min_amount` | float | 最低申购金额 |
| `p_value` | float | 单位面值 |
| `delist_date` | str | 退市日期 |
| `due_date` | str | 到期日期 |
| `duration_year` | float | 存续年限 |
| `exp_return` | str | 预期收益率 |
| `list_date` | str | 上市日期 |
| `purc_startdate` | str | 申购起始日 |
| `redm_startdate` | str | 赎回起始日 |

**数据量：** ~31,138 条记录（截至 2026-07）

### GET /fund/getFundNavData

基金净值数据。

**入参：**
```json
{"token": "JWT token", "symbol": "基金代码"}
```

**出参：**

| 列名 | 说明 |
|:-----|:------|
| `symbol` | 基金代码 |
| `nav_date` | 净值日期 |
| `unit_nav` | 单位净值 |
| `accum_nav` | 累计净值 |
| `adj_nav` | 复权净值 |
| `total_netasset` | 总净资产（覆盖率不足 10%） |
| `net_asset` | 净资产 |
| `accum_div` | 累计分红 |
| `ann_date` | 公告日期 |

### GET /fund/getFundPortfolioData

基金持仓数据。

**入参：**
```json
{"token": "JWT token", "symbol": "基金代码"}
```

**出参：**

| 列名 | 说明 |
|:-----|:------|
| `symbol` | 基金代码 |
| `stock_symbol` | 持仓股票代码 |
| `mkv` | 持仓市值 |
| `amount` | 持仓数量 |
| `stk_mkv_ratio` | 占股票市值比 |
| `stk_float_ratio` | 占流通股比 |
| `end_date` | 持仓截止日期 |
| `ann_date` | 公告日期 |

## 注意事项

1. `getAllFunds` 不支持服务端过滤——所有过滤在客户端（DataFrame）完成
2. `getFundNavData` 的单次查询结果集受套餐限额限制（约 50 只基金一批）
3. `total_netasset`（总净资产）字段覆盖率不足 10%，不适合用于全市场规模统计
4. 基金子类 ETF/LOF/FOF 无独立字段，需通过基金名称关键词匹配
5. API 权限分等级，优先股等高级数据需联系 PandaAI 开通
