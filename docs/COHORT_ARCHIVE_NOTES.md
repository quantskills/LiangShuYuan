# 量枢院往期 Skill 外部独立建仓与归档说明

更新日期：`2026-12-11`

## 1. 架构与迁出汇总

- `quantskills/LiangShuYuan` 不在仓库内部存放 Skill 源码，仅承担量枢院介绍、公开荣誉榜、外部仓库导航与三平台实测策略展厅职责。
- 量枢院 1～4 期全部 **122 项**验收通过 Skill/Agent 均托管于 `quantskills` 组织外部独立仓库（合计 **123** 个仓库，所有仓库 `README.md` 开头均已写入统一的量枢院醒目标识与成员昵称）：
  - **75 个原有 `PUBLIC` 组织仓库**（对应 74 项，二期 `JUL-03` 对应 2 仓）：保留原仓并补充顶部量枢院标识与成员署名。
  - **10 个全量历史扫描干净的原 `PRIVATE` 组织仓库**：已转为 `PUBLIC` 并补充顶部量枢院标识与成员署名。
  - **1 个原 `PRIVATE` 组织仓库保留私有**：`quantskills/alpha-a2-first-limit-up-with-low-open` 因早期初始提交历史中检出遗留明文凭据，按安全策略跳过公开并保持 `PRIVATE`（已在仓内 `README.md` 补充量枢院标识）。
  - **37 个新建 `PUBLIC` 组织仓库**：将原未入组织的 37 项清洗脱敏 Skill 独立建仓发布至 `quantskills` 组织并统一补充顶部量枢院标识与成员署名。
- **未单独建 Skill 仓的 11 项通过成果**（纯 EVO/QUBE 策略、重型实验数据包或无效链接）：已在 [三平台实测策略展厅](https://quantskills.github.io/LiangShuYuan/) 中完整展示策略思路与平台实测结论。

## 2. 37 个新迁出独立公开仓库清单

| 期次 | 题号/编号 | 作者 | 标题 | 独立公开仓库 |
|---|---|---|---|---|
| `LEGACY-2026-01` | `A5` | **王哲** | 涨停炸板回封 | [`quantskills/skill-lsy-a5-limitup-reopen-alpha`](https://github.com/quantskills/skill-lsy-a5-limitup-reopen-alpha) |
| `LEGACY-2026-01` | `A7` | **春和景明** | 概念热度因子 | [`quantskills/skill-lsy-a7-concept-heat-factor`](https://github.com/quantskills/skill-lsy-a7-concept-heat-factor) |
| `LEGACY-2026-01` | `A8` | **ELVES郭建林** | 隔夜集合竞价 | [`quantskills/skill-lsy-a8-overnight-call-auction`](https://github.com/quantskills/skill-lsy-a8-overnight-call-auction) |
| `LEGACY-2026-02` | `JUL-06` | **logan** | 关联交易审计 | [`quantskills/skill-related-party-transaction-audit`](https://github.com/quantskills/skill-related-party-transaction-audit) |
| `LEGACY-2026-02` | `JUL-07` | **logan** | 股权性质分类地图 | [`quantskills/skill-equity-nature-mapper`](https://github.com/quantskills/skill-equity-nature-mapper) |
| `LEGACY-2026-02` | `JUL-08` | **logan** | 定期报告披露日历 & 预告一致性 | [`quantskills/skill-disclosure-calendar`](https://github.com/quantskills/skill-disclosure-calendar) |
| `LEGACY-2026-02` | `JUL-22` | **李其鸿** | 全品类基金分类总览 | [`quantskills/skill-fund-category-overview`](https://github.com/quantskills/skill-fund-category-overview) |
| `LEGACY-2026-02` | `JUL-23` | **李其鸿** | 优先股股息 / 评级 / 信用监控 | [`quantskills/skill-preferred-stock-monitor`](https://github.com/quantskills/skill-preferred-stock-monitor) |
| `LEGACY-2026-02` | `JUL-30` | **王哲** | ETF 折溢价套利扫描 | [`quantskills/skill-etf-premium-scan`](https://github.com/quantskills/skill-etf-premium-scan) |
| `LEGACY-2026-02` | `JUL-31` | **王哲** | 彼得林奇 PEG 成长股猎手 | [`quantskills/skill-lynch-peg-hunter`](https://github.com/quantskills/skill-lynch-peg-hunter) |
| `LEGACY-2026-02` | `JUL-43` | **Jahseh** | 诉讼仲裁风险追踪 | [`quantskills/skill-litigation-arbitration-tracker`](https://github.com/quantskills/skill-litigation-arbitration-tracker) |
| `LEGACY-2026-02` | `JUL-45` | **Stephen_** | A 股除息前后套利 | [`quantskills/skill-a-share-dividend-arb`](https://github.com/quantskills/skill-a-share-dividend-arb) |
| `LSY-03` | `TS-LSY03-003` | **Stephen_** | CTA低频趋势跟踪策略环境skill | [`quantskills/skill-futures-trend-environment`](https://github.com/quantskills/skill-futures-trend-environment) |
| `LSY-03` | `TS-LSY03-013` | **logan** | 龙虎榜席位机构或游资skill | [`quantskills/skill-lhb-seat-classifier`](https://github.com/quantskills/skill-lhb-seat-classifier) |
| `LSY-03` | `TS-LSY03-014` | **logan** | 公司公告利好利空打分agent | [`quantskills/skill-announcement-scoring`](https://github.com/quantskills/skill-announcement-scoring) |
| `LSY-03` | `TS-LSY03-015` | **logan** | 策略打分agent | [`quantskills/skill-strategy-scoring`](https://github.com/quantskills/skill-strategy-scoring) |
| `LSY-03` | `TS-LSY03-022` | **Roland** | 生产环境 Alpha 因子漂移与健康监控 Agent | [`quantskills/agent-alpha-health-monitor`](https://github.com/quantskills/agent-alpha-health-monitor) |
| `LSY-03` | `TS-LSY03-023` | **Roland** | 量化研究计算 DAG 与增量缓存 SKILL | [`quantskills/skill-research-dag-cache`](https://github.com/quantskills/skill-research-dag-cache) |
| `LSY-03` | `TS-LSY03-032` | **Xyy** | skill accounting red flag detector | [`quantskills/skill-accounting-red-flag-detector`](https://github.com/quantskills/skill-accounting-red-flag-detector) |
| `LSY-03` | `TS-LSY03-035` | **久思** | 时间序列模型进行模型预测和统计套利 | [`quantskills/skill-timeseries-stat-arb`](https://github.com/quantskills/skill-timeseries-stat-arb) |
| `LSY-04` | `LSY04-Q14` | **Xyy** | 期货情绪与资金代理相对价格趋势有多少增量 | [`quantskills/skill-lsy-q14-oi-trend-ablation`](https://github.com/quantskills/skill-lsy-q14-oi-trend-ablation) |
| `LSY-04` | `LSY04-Q16` | **裴景峰** | 执行调度在不同市场状态下何时比立即成交更合算 | [`quantskills/skill-lsy-q16-futures-execution-regimes`](https://github.com/quantskills/skill-lsy-q16-futures-execution-regimes) |
| `LSY-04` | `LSY04-Q11` | **熊出来没** | 隐含波动率信息是否改善期货仓位管理 | [`quantskills/skill-lsy-q11-pta-iv-position-sizing`](https://github.com/quantskills/skill-lsy-q11-pta-iv-position-sizing) |
| `LSY-04` | `LSY04-Q15` | **房铎** | 期货研究结论的统一基准与排名翻转检查 | [`quantskills/skill-lsy-q15-ranking-flip-framework`](https://github.com/quantskills/skill-lsy-q15-ranking-flip-framework) |
| `LSY-04` | `LSY04-E5` | **logan** | 策略放行协议能否拦住真实错误并少误伤 | [`quantskills/skill-lsy-e05-strategy-gate`](https://github.com/quantskills/skill-lsy-e05-strategy-gate) |
| `LSY-04` | `LSY04-Q13` | **Stephen_** | 产业链价差的基本面约束是否比纯统计配对更可靠 | [`quantskills/skill-lsy-q13-industry-chain-spread-arb`](https://github.com/quantskills/skill-lsy-q13-industry-chain-spread-arb) |
| `LSY-04` | `LSY04-E17` | **logan** | AI研究追加计算是否物有所值 | [`quantskills/skill-lsy-e17-ai-research-compute-scaling`](https://github.com/quantskills/skill-lsy-e17-ai-research-compute-scaling) |
| `LSY-04` | `LSY04-Q29` | **李其鸿** | 回撤约束下的分数Kelly仓位 | [`quantskills/skill-lsy-q29-kelly-position-sizing`](https://github.com/quantskills/skill-lsy-q29-kelly-position-sizing) |
| `LSY-04` | `LSY04-Q23` | **林木茂盛🌳** | 夜盘、日盘与跳空收益分解 | [`quantskills/skill-lsy-q23-futures-session-split`](https://github.com/quantskills/skill-lsy-q23-futures-session-split) |
| `LSY-04` | `LSY04-E20` | **沐泽** | 从决策日志定位AI交易流程的盈亏来源 | [`quantskills/skill-lsy-e20-evo-pnl-attribution`](https://github.com/quantskills/skill-lsy-e20-evo-pnl-attribution) |
| `LSY-04` | `LSY04-E14` | **logan** | 失败研究记忆能否减少重复试错 | [`quantskills/skill-lsy-e14-failure-memory`](https://github.com/quantskills/skill-lsy-e14-failure-memory) |
| `LSY-04` | `LSY04-E12` | **林木茂盛🌳** | AI策略同质化检测与多样性约束 | [`quantskills/skill-lsy-e12-strategy-diversity`](https://github.com/quantskills/skill-lsy-e12-strategy-diversity) |
| `LSY-04` | `LSY04-Q27` | **熊出来没** | 因果趋势去噪能否减少CTA假突破 | [`quantskills/skill-lsy-q27-causal-trend-denoising-cta`](https://github.com/quantskills/skill-lsy-q27-causal-trend-denoising-cta) |
| `LSY-04` | `LSY04-Q26` | **林木茂盛🌳** | 天气或航运数据是否带来独立交易信息 | [`quantskills/skill-lsy-q26-weather-agri-chain`](https://github.com/quantskills/skill-lsy-q26-weather-agri-chain) |
| `LSY-04` | `LSY04-Q30` | **房铎** | 商品板块内相对强弱轮动 | [`quantskills/skill-lsy-q30-commodity-sector-rotation`](https://github.com/quantskills/skill-lsy-q30-commodity-sector-rotation) |
| `LSY-04` | `TS202610304DC56F01` | **裴景峰** | 国债期货曲线分析-基于CTD与转换因子的DV01中性构仓及曲线形态识别 | [`quantskills/skill-lsy-qs-rates-curve-on-demand`](https://github.com/quantskills/skill-lsy-qs-rates-curve-on-demand) |
| `LSY-04` | `TS20261030DAFB3AFD` | **裴景峰** | 从多头的股指期货的基差管理的优化路径建立指数增强的配置效果 | [`quantskills/skill-lsy-qs-index-futures-basis-research`](https://github.com/quantskills/skill-lsy-qs-index-futures-basis-research) |

## 3. 10 个由私有转为公开的仓库 + 1 个保留私有仓库

| 期次 | 题号/编号 | 作者 | 仓库 | 最终可见性 | 说明 |
|---|---|---|---|---|---|
| `LEGACY-2026-01` | `A2` | **林木茂盛🌳** | [`quantskills/alpha-a2-first-limit-up-with-low-open`](https://github.com/quantskills/alpha-a2-first-limit-up-with-low-open) | `PRIVATE` | 早期提交含历史凭据，按安全策略保持私有 |
| `LEGACY-2026-01` | `F11` | **Tibo今天按了吗** | [`quantskills/alpha-f11-seat-ensemble`](https://github.com/quantskills/alpha-f11-seat-ensemble) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LEGACY-2026-01` | `F2` | **Stephen_** | [`quantskills/alpha-f001-seat-long-short-disagreement`](https://github.com/quantskills/alpha-f001-seat-long-short-disagreement) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LEGACY-2026-01` | `F4` | **Tibo今天按了吗** | [`quantskills/alpha-f4-oipd`](https://github.com/quantskills/alpha-f4-oipd) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LEGACY-2026-01` | `F7` | **🍀Julie🍀** | [`quantskills/F7_Lei`](https://github.com/quantskills/F7_Lei) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LSY-03` | `TS-LSY03-001` | **熊出来没** | [`quantskills/skill-market-moving-average-width-scanning`](https://github.com/quantskills/skill-market-moving-average-width-scanning) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LSY-03` | `TS-LSY03-002` | **熊出来没** | [`quantskills/skill-sector-group-pocket-pivot`](https://github.com/quantskills/skill-sector-group-pocket-pivot) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LSY-03` | `TS-LSY03-004` | **林木茂盛🌳** | [`quantskills/pandaai-dsh-plugins`](https://github.com/quantskills/pandaai-dsh-plugins) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LSY-03` | `TS-LSY03-006` | **房铎** | [`quantskills/future-volatility-compression`](https://github.com/quantskills/future-volatility-compression) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LSY-04` | `LSY04-Q3` | **易斋** | [`quantskills/minute-signal-vwap-study`](https://github.com/quantskills/minute-signal-vwap-study) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |
| `LSY-04` | `LSY04-Q1` | **易斋** | [`quantskills/futures-cost-calibration-ag-im-rb`](https://github.com/quantskills/futures-cost-calibration-ag-im-rb) | `PUBLIC` | 全量历史无凭据，已转公开并加顶标 |

## 4. 未单独建 Skill 仓的 11 项通过成果（已展示于策略展厅）

| 期次 | 编号 | 板块/题号 | 标题 |
|---|---|---|---|
| `LSY-03` | `TS-LSY03-005` | `QUBE` | 分时图横盘突破 |
| `LSY-03` | `TS-LSY03-026` | `EVO` | A股港股AH折价溢价策略 |
| `LSY-03` | `TS-LSY03-034` | `QUBE` | 多周期K线形态识别与相似历史走势匹配工具 |
| `LSY-04` | `TS202610191DA3B4` | `LSY04-E1` | 同等预算下哪种AI研究分工更有效 |
| `LSY-04` | `TS202610192710A5` | `LSY04-E4` | 事件冲击从可见时间到商品交易结果的证据链 |
| `LSY-04` | `TS202610193BA4D4` | `LSY04-E10` | 组合保证金与尾部风险控制能否避免资金链断裂 |
| `LSY-04` | `TS202610195C28DE` | `LSY04-E2` | AI策略搜索的迭代预算与样本外退化 |
| `LSY-04` | `TS202610196A60A4` | `LSY04-E9` | 已有AI策略的成本与执行延迟失效边界 |
| `LSY-04` | `TS20261019AAFEA6` | `LSY04-E8` | 策略经济解释能否经得起反例与机制检验 |
| `LSY-04` | `TS20261019FBD3F0` | `LSY04-E7` | 策略间动态资金分配何时优于静态配置 |
| `LSY-04` | `TS202610206A88FE` | `LSY04-E11` | 植入已知信号，测试AI研究发现率与误报率 |
