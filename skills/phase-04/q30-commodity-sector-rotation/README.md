# 商品板块内相对强弱轮动策略｜提交版

## 1. 提交内容与结果口径

本包可独立运行，**不依赖 QuantStudio、不要求联网、不要求 PandaData SDK 登录**。Python 3.10 及以上，策略及核验程序仅使用标准库；只有运行单元测试时另需 pytest。

包含完整离线策略、真实 PandaData 行情及追溯信息、完整合成案例和结果、输入核验与自动测试。按已确认的提交口径，结果分为两类，**不得混淆**：

| 类别 | 文件 | 可以证明什么 |
|---|---|---|
| 真实行情核验 | `results/market_audit.json` | 真实合约价格、暖机窗口、候选持仓/退出及分钟数据的行级覆盖 |
| 合成费用回测案例 | `examples/synthetic/report.json` 及四份 CSV | 选仓、整数手、费用、滑点、风控、三分支账本和 1,000 个安慰剂的功能可运行 |

**真实历史费率及 PIT 证据未获认证，未提供真实市场费后净值或盈利结论。** 合成案例中的价格、费用、保证金和发布日期都是测试设定，所有案例结果均标注 `SYNTHETIC_NOT_VENDOR` 或同义分类。真实行情完整不等于真实策略已通过执行或绩效验收。

## 2. 三步使用

解压 ZIP，进入其中的 `commodity_rotation/`，再执行以下命令。Windows 若 `python` 不可用，可将它替换为 `py -3.13`。

```text
# 第一步：核验所有随包文件哈希、真实数据和示例账本
python -m src.submission_verify

# 第二步：从确定性生成器完整重跑费用回测示例
python -m src.submission_demo --out examples/synthetic --placebos 1000

# 第三步：复算真实数据核验结果，不生成未经证实的业绩
python -m src.submission_market --out results/market_audit.json
```

也可一条命令重新生成 1,000 个安慰剂并比对随包结果：

```text
python -m src.submission_verify --reproduce-case
```

本提交版 **53 项核心单元测试已通过**。复跑测试（仅在已安装 pytest 时）：

```text
python -m pytest tests -q -p no:cacheprovider --basetemp results/test_tmp
```

重跑案例会覆盖指定输出目录中同名案例结果。需保留原版时改为 `--out results/my_synthetic_run`。不要将案例数据或测试发布日期写入真实行情目录。浮点结果在不同 Python/系统间可能有末位差异，复现比较使用数值容差，而非跨环境逐字节相同的承诺。

## 3. 完整功能实现

- **信号**：60 日滞后选约结算收益，除以 20 日年化波动（下限 0.05）。每个日收益前后端点使用同一个真实合约；整个窗口允许换月，不能将跨合约价差当利润。
- **调仓**：每个自然周最后一个共同观察交易日收盘决策，下一共同交易日日盘开盘模拟执行。固定至少三板块，每板块至少三个合格品种，最强多、最弱空。
- **仓位**：按权益、等板块名义额度、合约乘数、整数手及决策前 20 日成交量中位数与 1% 参与率限制分配；执行日分钟量仅作事后容量情景检查。
- **费用**：区分每手与名义金额比例；开、平、平今费用及滑点单独记账。费用、分钟数据、旧仓结算或历史规则缺失时拒绝静默补零。
- **规则版本**：按完整真实合约、有效期、决策前可得版本选择；无隐式品种费率回退，重叠或未来公布版本不允许使用。
- **风控**：板块及全组合敞口、整数手舍入后中性偏差、保证金、成交量、涨跌停及旧仓连续性检查；采用整篮子拒单情景，拒绝后保留旧仓，并不是交易所提供的原子篮子机制。
- **对照**：中性轮动、同池等权多头、正向动量多头、固定种子 1,000 个中性安慰剂。不同方向敞口不能简单解释为中性 alpha。
- **输出**：每日权益、净损益、费用、滑点、旧仓/目标仓/实际仓和拒绝原因；汇总收益、Sharpe、回撤、换手手数及费用；主策略 2/4 tick 压力情景。
- **最低结构**：61 个价格锚点暖机、至少 252 个观察期执行日期、周结构覆盖不少于 80%。实际拒单后的执行覆盖仍由最终账本检查。

示例 Sharpe、安慰剂经验 p 和压力结果用于验证程序输出，**不是针对实际市场的显著性或交易优势认证**，不提供真实费后边际结论。

## 4. 案例及结果解读

### 案例 A：完整合成费用回测

调用 `src.submission_demo` 会生成三板块、九个虚构合约、314 个工作日，先暖机再运行 253 个执行日。

| 参数 | 测试设定，非真实交易规则 |
|---|---|
| 初始权益 | 10,000,000 |
| 开/平/平今费用 | 每手 1 / 2 / 3 |
| 最小价位、合约乘数、保证金 | 0.01 / 10 / 10% |
| 主情景滑点 | 1 tick；另有 2/4 tick 压力结果 |
| 安慰剂 | 1,000 个，种子 20261027 |

查看 `examples/synthetic/report.json` 的 `metrics.strategy/equal/direction`。`ledger_strategy.csv`、`ledger_equal.csv`、`ledger_direction.csv` 可核对逐日账本；每行满足“后权益＝前权益＋净损益”。`placebo_returns.csv` 保存所有 1,000 个模拟对照，报告不重复存放同一数组。

随包案例的实际运行结果如下，**仅为人工数据功能结果，不是市场业绩**：

| 分支 | 结束权益 | 测试净收益率 | 已发生费用 | 已发生滑点成本 |
|---|---:|---:|---:|---:|
| 中性轮动 | 10,572,240.00 | 5.7224% | 6,000.00 | 600.00 |
| 等权多头 | 11,061,517.55 | 10.6152% | 8,490.00 | 817.40 |
| 方向动量多头 | 10,720,265.00 | 7.2027% | 3,000.00 | 300.00 |

结束权益按每日结算盯市；**未强制期末清仓，不包含尚未发生的期末平仓费**。人工价格趋势解释了此案例的稳定收益与偏高 Sharpe，不应据此评价真实策略的经济价值。

案例直接调用离线计算核心，不给合成数据贴 PandaData 标签，也不修改真实数据入口的来源闸门。该生成器不是交易日历来源或真实市场模型，其人工趋势不支持任何盈利推断。

### 案例 B：真实 PandaData 行级核验

随包真实数据：**90 个真实合约、8,657 行日线；3,231 条主力记录、359 个日期；4,215 行分钟数据**。九品种为 A/M/Y、CU/AL/ZN、I/J/JM；日期 2024-01-02—2025-06-30。

修复春节后 CU2403.SHF / 2024-02-19 漏行后，核验结果：

| 项目 | 结果 |
|---|---:|
| 60 日收益窗口 | 576/576 |
| 20 日量窗口 | 576/576 |
| 同真实合约收益端点 | 34,560/34,560 |
| 潜在周持仓/退出日线 | 3,204/3,204 |
| 主力及上周旧仓分钟对 | 640/640 |
| 周执行日期 / 研究观察期日期 | 64 / 293 |

原始分钟标签为 09:01—09:05，当前 `[09:00,09:05)` 只使用四个标签。没有认证整五分钟区间、开盘前可得的执行量或真实开盘成交。发生多次拒单后旧仓可能保留更久，上表不预先认证这类实际持仓路径。

### 案例 C：缺输入时安全拒绝

```text
python -m src.run_offline --project . --out results/real --sectors 油脂 有色 焦煤钢矿 --oos-start 20240415 --initial-equity 10000000 --placebos 1000
```

当前应输出 `INPUT_REJECTED` 并返回退出码 **2**，不写出真实费后报告。这是预期的安全行为，不是用合成结果替代真实费用。后续同源输入完整且通过结构审计后，此入口可写出条件性真实数据研究账本，仍须独立认证上游发布时间和成交假设。

## 5. 真实费后回测输入契约

| 路径 | 必要字段 |
|---|---|
| `raw/future_daily.csv` | symbol,date,settlement,pre_settlement,day_session_open,volume,open_interest,limit_up,limit_down |
| `raw/future_min.csv` | symbol,trading_date,datetime,volume |
| `raw/dominant.csv` | date,underlying_symbol,symbol,available_at,source_id |
| `config/sector_membership.csv` | underlying_symbol,exchange,sector,effective_from,effective_to,available_at,source_id |
| `config/fees.csv` | symbol_or_underlying,effective_from,effective_to,available_at,fee_open,fee_close,fee_close_today,fee_unit,tick_size,source_id |
| `config/contract_rules.csv` | symbol_or_underlying,effective_from,effective_to,available_at,contract_multiplier,margin_rate,source_id |
| `raw/manifest.csv` | local_path,vendor,method,params_json,row_count,sha256,license_scope |

有效期左闭右开；`symbol_or_underlying` 当前实现只接受完整合约代码；fee_unit 为 `per_lot` 或 `notional_rate`；上述六个数据表各需来源清单一行、本地原字节 SHA-256、真实 PandaData 方法/参数和授权范围。`raw/provenance.json` 是当前行情追溯清单，**不是**上述包含历史费用/PIT 证据的六表清单。

当前 `dominant_source.csv` 只保留源字段，不能简单复制日期生成 `available_at`。官方主力文档的 17:35—17:55 清洗窗口不等于历史首次公布时钟。完整公开目录及 98 份接口详情未发现可用的额外历史期货费率/价位版本接口；结论不代表 PandaData 内部没有其他数据。不得用期权费率、快照保证金或当前连续别名映射替代历史规则。

## 6. 文件布局与精简原则

- `src/`：15 个必要模块；信号、选仓、风险、账本、来源/结构闸门、案例与核验。
- `tests/`：核心功能及错误路径测试；无需联网或 SDK。
- `raw/`：三份真实行情、三份逐行追溯表、一份来源清单。追溯表不是行情副本，只记录行键与源请求。
- `examples/synthetic/`：一份案例报告、三份账本、一份安慰剂结果。
- `results/market_audit.json`：一份可复算真实行情核验结果。
- `SHA256SUMS.txt`：除自身外所有提交文件的 SHA-256。

不包含历史提交包、下载探针、重复源响应/CSV、Parquet/DuckDB 副本、公开文档转储、缓存、调试日志或验证临时目录。来源清单中 `*_archive_path_not_bundled` 是工作区原档案的追溯描述，**不是缺失的运行依赖**；本包运行完全自包含。未主张对第三方公开再分发行情的许可。

本报告基于公开数据与规则化分析生成，仅供研究参考，不构成任何投资建议。
