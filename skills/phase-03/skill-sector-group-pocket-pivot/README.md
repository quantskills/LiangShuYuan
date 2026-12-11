# Sector Group Pocket Pivot

行业组 Pocket Pivot 共振扫描 Skill，用于研究与验证股票级 Pocket Pivot、申万二级行业聚合状态，以及固定队列事件研究。

本仓库提供可复现的离线扫描、离线回放、离线验证和显式在线验证入口。正式输入边界是 PandaData 网关或声明完整的离线 fixture；本地 fixture 不能证明实时数据、社区审核或实盘可交易性。

## 社区状态

这是社区研究工具，不代表 QuantSkills、PandaData、Codex、Claude Code、Hermes、OpenClaw 或任何数据提供方的官方背书。当前仓库未声明已通过外部社区收录或人工审查。

当前发布仓库是 `quantskills/skill-sector-group-pocket-pivot`，符合 QuantSkills 社区的小写连字符命名规范。仓库位置或组织成员身份不表示官方认可、认证或生产可用。

维护方式：由本仓库贡献者共同维护。许可证：`GPL-3.0-only`，详见 `LICENSE`。

## 方法来源与改编

股票级 Pocket Pivot 规则参考 Gil Morales 与 Chris Kacher 公开介绍的 Pocket Pivot 方法。本项目是面向 A 股研究的独立改编，增加了申万二级行业聚合、历史时点成分处理、行业外基准比较、确定性离线验证和固定队列事件研究。该署名仅说明方法背景，不表示原作者审核、赞助、认证或背书本项目。

## 数据、假设与参数

- 数据来源：在线模式通过 PandaData 网关读取交易日历、证券状态、申万二级行业成分和日线数据；离线模式只读取用户明确提供的 fixture。PandaData 是数据接口来源，不表示其认可本项目。
- 价格与成交证据：价格形态使用复权行情；成交量、成交额、交易状态和涨跌停字段使用原始行情，二者不得混用。
- 历史时点：行业成员、上市状态和可交易状态按分析日期判断，历史扫描不得使用未来成分或未来价格。
- 默认参数：基础区间为 40/30/20/15 个交易日；行业至少 8 只合格成员、覆盖率至少 90%、当日至少 3 个信号、信号率至少 10%、相对行业外市场信号率至少 1.5 倍、Fisher 单侧检验值小于 0.05、信号质量中位数至少 60 分。完整参数及版本以 `sector-group-pocket-pivot/config/defaults.yml` 为唯一依据。
- 统计口径：行业市场倍数使用行业外股票作为基准；统计显著性描述信号集中程度，不等同于未来收益显著。

## 快速开始

```bash
uv run python sector-group-pocket-pivot/scripts/validate.py --offline
uv run python sector-group-pocket-pivot/scripts/scan.py --date YYYYMMDD --offline-fixture PATH
uv run python sector-group-pocket-pivot/scripts/event_study.py --offline --offline-fixture PATH
```

在线模式必须显式使用 `--online` 并自行配置 PandaData 凭据；凭据不得写入日志或提交到仓库。离线验证未覆盖的在线能力必须保持“未验证”，不能表述为通过。

## 输出与证据

扫描输出包含规则版本、数据版本、分析日期、覆盖率、行业状态、质量指标、统计指标、警告和免责声明。引用结果时分别报告数量/比例、质量和统计证据，并先验证发布 manifest 与哈希。

目录名 `sector-group-pocket-pivot-production/` 仅表示已发布的研究产物格式，不表示这些结果已经过实盘验证或可以直接用于生产交易。该目录属于本地生成产物，当前不纳入 Git 提交；应在使用当前规则重新生成并通过 manifest 校验后再发布。

## 已知限制与风险边界

- Pocket Pivot 和行业共振属于研究信号，可能产生误报、滞后、参数敏感和市场状态失效。
- 离线测试只验证代码与固定样例行为；它不能证明在线数据完整、信号具有预测能力或订单能够成交。
- 事件研究不包含完整的交易成本、滑点、涨跌停成交约束、组合构建和退出规则，不能直接解释为可实现收益。
- 数据许可和账户权限由使用者自行确认；凭据、私有数据和生成的敏感产物不得提交到公开仓库。

## 免责声明

本项目仅供研究与教育，不构成投资建议，不承诺收益，也不保证数据完整、信号有效、执行质量或未来表现。

详见英文说明 `README.en.md`、根入口 `SKILL.md`、内层运行契约和 `references/`。
