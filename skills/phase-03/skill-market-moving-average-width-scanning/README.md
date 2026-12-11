# 市场均线宽度扫描

这是一个由 `WesleyWu2020` 维护的 QuantSkills **Community Project**。项目尚未经过
QuantSkills 的官方审核、认证或批准，不代表 QuantSkills、PandaData、任何交易所或
指数编制机构的官方立场或背书，也不应被视为生产可用服务。

本项目用于研究中国股票市场中有多少符合条件的证券位于 5/20/60/120 日简单移动
平均线之上，并结合指数表现、市场间结构和因果峰值证据，生成可审计的市场宽度结果。
它仅供研究与教育使用，不构成投资建议。

## 支持场景与边界

支持的五个股票池为全 A、沪深 300、中证 500、创业板和科创 50。适合用于市场宽度
研究、历史回填、跨市场比较、状态分类和离线产物验证。

本项目不是交易执行器、收益预测器、择时承诺、个性化投资服务或官方数据源替代品。
市场宽度是描述性指标；任何状态标签都不表示未来收益、安全性或交易建议。

## 数据来源与主要假设

- 行情、交易日历、证券状态、指数成分和指数收盘数据来自配置的 PandaData 网关；
  PandaData 并未因此对本项目作出背书。
- 证券价格使用前复权（`qfq`）。它可以降低除权除息或拆并股缺口对均线穿越的干扰，
  但新发生的公司行动可能导致历史前复权序列被追溯重算，因此发布结果使用
  `data_version` 标识数据版本。
- 全 A 股票池按交易日检查上市时间、停牌、风险警示和有效日期；指数股票池使用不晚于
  分析日的最近历史权重快照，禁止使用未来成分快照回填历史。
- 默认分析截止日必须是已完成交易日；默认回填区间为截至该日的三年。
- 数据网关凭据只能由部署环境通过进程环境提供，不得写入命令、配置、日志或产物。

第三方数据的访问权、许可和使用条件由用户与相应提供方负责。本仓库不包含私有数据集。

## 安装

```bash
cd market-moving-average-width-scanning
python -m pip install -e .
```

默认配置位于 `config/defaults.yml`。

## 使用

```bash
python scripts/scan.py daily --config config/defaults.yml --output-dir output
python scripts/scan.py backfill --start-date 2023-08-13 --end-date 2026-08-11 --output-dir output
python scripts/validate.py --offline --config-only --config config/defaults.yml
python scripts/validate.py --online --config config/defaults.yml
```

`daily` 扫描一个已完成交易日；`backfill` 扫描日期区间；
`validate --offline --config-only` 在不读取生产产物时检查配置；
`validate --offline --output PATH` 校验明确指定的发布目录；`validate --online` 检查配置与
交易日历访问。输出模式支持 `all`、`json`、`markdown`、`parquet` 和 `manifest`。

## 默认参数

- 均线窗口：5、20、60、120 个交易日
- 历史百分位窗口：严格使用当前行之前的 250 个观测
- 变化窗口：5、20 个交易日
- 最短上市时间：60 个交易日
- 覆盖率门槛：低于 0.90 阻断，0.90 至低于 0.95 警告
- 状态百分位：低位 0.10、高位 0.90；确认期 2 日
- 排列容差：1%；峰值回看：20 日；最低峰值跌幅：5%

完整公式、状态规则和数据契约见
[`market-moving-average-width-scanning/SKILL.md`](market-moving-average-width-scanning/SKILL.md)。

## 产物与验证

发布结果包含最新状态和质量 JSON、Markdown 报告，以及
`universe_membership`、`breadth`、`derived_indicators`、`market_states`、
`index_comparison`、`pairwise_spreads` 六类 Parquet 历史表。`MANIFEST.json` 记录
数据日期、规则/数据版本、验证状态和每个发布文件的 SHA-256。

发布门检查 schema、主键、日期覆盖、因果性、数据覆盖率、Parquet 重读、报告完整性和
manifest 哈希。低覆盖率、未来成分快照、无效价格、重复主键或校验失败会阻断有效发布。

## 已知限制与风险

结果可能受到数据源中断或修订、历史成分质量、停牌和风险警示过滤、IPO 历史不足、
长窗口缺失、幸存者偏差以及前复权历史序列追溯变化的影响。历史验证不能保证未来表现，
状态分类也不能消除模型风险、数据风险、流动性风险或市场极端事件风险。

引用任何发布结果时必须注明产物的数据日期，并附上：**仅供研究与教育使用，不构成投资建议。**

## 项目与许可证

- 上游组织：[QuantSkills](https://github.com/quantskills)
- 上游仓库：[skill-market-moving-average-width-scanning](https://github.com/quantskills/skill-market-moving-average-width-scanning)
- 维护者：`WesleyWu2020`
- 许可证：GPL-3.0-only，见 [LICENSE](LICENSE)
