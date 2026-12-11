# 量枢院往期 Skill 归档与清洗说明

生成日期：`2026-12-11`

## 1. 收录口径汇总（量枢院 1～4 期）

- 生产库 1～4 期验收通过（`COMPLETED`）成果共 **133 项**（另 5 项驳回 `REJECTED`、13 项未提交过期 `EXPIRED` 均不收录）。
- 按「Skill / Agent 类通过成果」口径，共收录与索引 **122 项**：
  - **74 项（75 个仓库）**：已在 `quantskills` 组织拥有独立 `PUBLIC` 仓库 → 在主 `README.md` 目录中外链索引，不重复复制源码。
  - **11 项**：原位于 `quantskills` 组织 `PRIVATE` 仓库 → 经审批一并清洗并公开收录进 `skills/`（原仓库保持不动）。
  - **37 项**：尚未在 `quantskills` 组织建仓的 Skill/Agent 成果 → 经清洗脱敏后收录进 `skills/`。
- **排除的 11 项通过成果**（非 Skill 的纯 EVO/QUBE 策略、重型实验数据包或无效链接）：

| 期次 | 任务编号 | 板块/题号 | 标题 | 说明 |
|---|---|---|---|---|
| `LSY-03` | `TS-LSY03-005` | `QUBE` | 分时图横盘突破 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-03` | `TS-LSY03-026` | `EVO` | A股港股AH折价溢价策略 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-03` | `TS-LSY03-034` | `QUBE` | 多周期K线形态识别与相似历史走势匹配工具 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-04` | `TS202610191DA3B4` | `LSY04-E1` | 同等预算下哪种AI研究分工更有效 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-04` | `TS202610192710A5` | `LSY04-E4` | 事件冲击从可见时间到商品交易结果的证据链 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-04` | `TS202610193BA4D4` | `LSY04-E10` | 组合保证金与尾部风险控制能否避免资金链断裂 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-04` | `TS202610195C28DE` | `LSY04-E2` | AI策略搜索的迭代预算与样本外退化 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-04` | `TS202610196A60A4` | `LSY04-E9` | 已有AI策略的成本与执行延迟失效边界 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-04` | `TS20261019AAFEA6` | `LSY04-E8` | 策略经济解释能否经得起反例与机制检验 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-04` | `TS20261019FBD3F0` | `LSY04-E7` | 策略间动态资金分配何时优于静态配置 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |
| `LSY-04` | `TS202610206A88FE` | `LSY04-E11` | 植入已知信号，测试AI研究发现率与误报率 | 非 Skill 纯 EVO/QUBE 策略、重型实验数据包或无效链接（按本仓 Skill/Agent 收录口径排除） |

## 2. 已在 `quantskills` 组织中的全部 85 项往期成果对照表

| 期次 | 任务编号 | 标题 | 原组织仓库 | 可见性 | 在本仓处理方式 |
|---|---|---|---|---|---|
| `LEGACY-2026-01` | `A1` | 龙虎榜资金追踪 | [`skill-a1-lhb-tracking`](https://github.com/quantskills/skill-a1-lhb-tracking) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `A2` | 首板低开低吸 | [`alpha-a2-first-limit-up-with-low-open`](https://github.com/quantskills/alpha-a2-first-limit-up-with-low-open) | `PRIVATE` | 源码收录至 `skills/phase-01/a2-first-limit-up-with-low-open` |
| `LEGACY-2026-01` | `A3` | 连板龙头接力 | [`skill-alpha-a3-streak-leader-relay`](https://github.com/quantskills/skill-alpha-a3-streak-leader-relay) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `A6` | 游资席位协同 | [`skill-alpha-a06-hotmoney-reversal`](https://github.com/quantskills/skill-alpha-a06-hotmoney-reversal) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `B2` | 复盘SKILL | [`skill-trade-review`](https://github.com/quantskills/skill-trade-review) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `B4` | 新闻助手（交易方向） | [`skill-news-sentiment-analyst`](https://github.com/quantskills/skill-news-sentiment-analyst) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `B6` | 涨停池动态管理 | [`skill-b6-limitup-pool`](https://github.com/quantskills/skill-b6-limitup-pool) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `B7` | 龙虎榜监控+席位标签库 | [`skill-b7-lhb-monitor`](https://github.com/quantskills/skill-b7-lhb-monitor) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `B10` | IC测试与因子评估体系 | [`skill-build-b10-factor-evaluation`](https://github.com/quantskills/skill-build-b10-factor-evaluation) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `B11` | 自动止盈止损+仓位管理 | [`skill-b11-auto-stop-loss-take-profit`](https://github.com/quantskills/skill-b11-auto-stop-loss-take-profit) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `B12` | 日内仓位动态管理 | [`skill-b12-intraday-position-manager`](https://github.com/quantskills/skill-b12-intraday-position-manager) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `F1` | 前20席位净持仓突变 | [`skill-alpha-f1-position-change`](https://github.com/quantskills/skill-alpha-f1-position-change) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `F2` | 席位多空分歧 | [`alpha-f001-seat-long-short-disagreement`](https://github.com/quantskills/alpha-f001-seat-long-short-disagreement) | `PRIVATE` | 源码收录至 `skills/phase-01/f2-seat-long-short-disagreement` |
| `LEGACY-2026-01` | `F4` | 持仓量-价格背离 | [`alpha-f4-oipd`](https://github.com/quantskills/alpha-f4-oipd) | `PRIVATE` | 源码收录至 `skills/phase-01/f4-oi-price-divergence` |
| `LEGACY-2026-01` | `F5` | 会员持仓集中度 | [`skill-alpha-f5-member-position-concentration`](https://github.com/quantskills/skill-alpha-f5-member-position-concentration) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `F6` | 家人席位反向因子 | [`skill-alpha-f6-family-position-reverse`](https://github.com/quantskills/skill-alpha-f6-family-position-reverse) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `F7` | 主力席位一致性因子 | [`F7_Lei`](https://github.com/quantskills/F7_Lei) | `PRIVATE` | 源码收录至 `skills/phase-01/f7-broker-pool-consensus` |
| `LEGACY-2026-01` | `F8` | 家人vs主力分歧因子 | [`skill-alpha-f8-family-main-divergence`](https://github.com/quantskills/skill-alpha-f8-family-main-divergence) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-01` | `F11` | 持仓集中度+席位类型复合因子 | [`alpha-f11-seat-ensemble`](https://github.com/quantskills/alpha-f11-seat-ensemble) | `PRIVATE` | 源码收录至 `skills/phase-01/f11-seat-ensemble` |
| `LEGACY-2026-02` | `JUL-01` | 财报季 Surprise / 暴雷猎手 Agent | [`agent-earnings-surprise-hunter`](https://github.com/quantskills/agent-earnings-surprise-hunter) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-02` | 公司治理综合评分 Agent | [`agent-corporate-governance-scanner`](https://github.com/quantskills/agent-corporate-governance-scanner) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-03` | 格雷厄姆深度价值 NCAV 筛选 | [`skill-graham-netnet-screener`](https://github.com/quantskills/skill-graham-netnet-screener) / [`skill-alpha-ncav-graham`](https://github.com/quantskills/skill-alpha-ncav-graham) | `PUBLIC / PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-04` | 邓普顿逆向全球价值 | [`skill-templeton-global-contrarian`](https://github.com/quantskills/skill-templeton-global-contrarian) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-05` | A 股定增折价解禁 Alpha | [`skill-a-share-placement-discount-alpha`](https://github.com/quantskills/skill-a-share-placement-discount-alpha) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-09` | ETF 净申赎资金流雷达 | [`skill-etf-flow-radar`](https://github.com/quantskills/skill-etf-flow-radar) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-10` | Autoencoder 无监督异常检测 | [`skill-dl-autoencoder-anomaly`](https://github.com/quantskills/skill-dl-autoencoder-anomaly) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-11` | Black-Litterman 组合优化 | [`skill-portfolio-blacklitterman`](https://github.com/quantskills/skill-portfolio-blacklitterman) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-12` | 举牌行为监控 | [`skill-equity-placard-watchlist`](https://github.com/quantskills/skill-equity-placard-watchlist) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-13` | 财报 / 公告 RAG 问答系统 ⚠️ | [`skill-llm-rag-financial-qa`](https://github.com/quantskills/skill-llm-rag-financial-qa) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-14` | 索罗斯反身性识别器 | [`skill-soros-reflexivity-detector`](https://github.com/quantskills/skill-soros-reflexivity-detector) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-15` | 累计担保风险扫描 | [`skill-guarantee-risk-scan`](https://github.com/quantskills/skill-guarantee-risk-scan) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-16` | 重大合同 Alpha 信号 | [`skill-material-contract-alpha`](https://github.com/quantskills/skill-material-contract-alpha) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-17` | 证监会批文进度追踪 | [`skill-csrc-approval-pipeline`](https://github.com/quantskills/skill-csrc-approval-pipeline) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-18` | 风险平价组合优化 | [`skill-portfolio-risk-parity`](https://github.com/quantskills/skill-portfolio-risk-parity) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-19` | CVaR 尾部风险优化 | [`skill-portfolio-cvar-optim`](https://github.com/quantskills/skill-portfolio-cvar-optim) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-20` | 巴菲特护城河 & 长期资本回报筛选 | [`skill-buffett-moat-screener`](https://github.com/quantskills/skill-buffett-moat-screener) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-21` | 克拉曼特殊情况投资 | [`skill-klarman-special-situations`](https://github.com/quantskills/skill-klarman-special-situations) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-24` | 宏观驱动行业轮动 Agent | [`agent-macro-driven-rotation`](https://github.com/quantskills/agent-macro-driven-rotation) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-25` | 多因子组合健康度守卫 Agent | [`agent-alpha-portfolio-guardian`](https://github.com/quantskills/agent-alpha-portfolio-guardian) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-26` | 财务报告审计意见扫描 | [`skill-audit-opinion-scanner`](https://github.com/quantskills/skill-audit-opinion-scanner) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-27` | GNN 股票关系图神经网络 | [`skill-dl-gnn-stock-graph`](https://github.com/quantskills/skill-dl-gnn-stock-graph) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-28` | 短期收益率均值回归 | [`skill-shortterm-mean-reversal`](https://github.com/quantskills/skill-shortterm-mean-reversal) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-29` | 巴菲特护城河 & 长期资本回报筛选 | [`skill-buffett-moat-screener-lavine-version`](https://github.com/quantskills/skill-buffett-moat-screener-lavine-version) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-33` | RL 组合权重优化 | [`skill-rl-portfolio-allocator`](https://github.com/quantskills/skill-rl-portfolio-allocator) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-34` | 芒格多元思维模型交叉验证 | [`skill-munger-mental-model`](https://github.com/quantskills/skill-munger-mental-model) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-35` | Purged K-Fold + Embargo 时序交叉验证 | [`skill-ml-purged-cv`](https://github.com/quantskills/skill-ml-purged-cv) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-36` | TCN 短线时序卷积网络 | [`skill-dl-tcn-shortterm`](https://github.com/quantskills/skill-dl-tcn-shortterm) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-37` | 港美股机构持股集中度 | [`skill-hk-us-institutional-concentration`](https://github.com/quantskills/skill-hk-us-institutional-concentration) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-38` | 港美股标准化基本面因子面板 | [`skill-hk-us-fundamental-factor`](https://github.com/quantskills/skill-hk-us-fundamental-factor) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-39` | LLM + 遗传编程混合 alpha 表达式生成 | [`skill-llm-alpha-generator`](https://github.com/quantskills/skill-llm-alpha-generator) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-40` | 分钟线 VWAP 偏离交易 | [`skill-microstructure-vwap-deviation`](https://github.com/quantskills/skill-microstructure-vwap-deviation) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-41` | 达利欧全天候资产配置 | [`skill-dalio-all-weather`](https://github.com/quantskills/skill-dalio-all-weather) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-42` | 西蒙斯风格统计套利配对交易 | [`skill-simons-pairs-trading`](https://github.com/quantskills/skill-simons-pairs-trading) | `PUBLIC` | 外链索引 |
| `LEGACY-2026-02` | `JUL-44` | 基金隐含风格透视 | [`skill-fund-holding-xray`](https://github.com/quantskills/skill-fund-holding-xray) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-001` | 市场均线宽度与冷热状态扫描 SKILL | [`skill-market-moving-average-width-scanning`](https://github.com/quantskills/skill-market-moving-average-width-scanning) | `PRIVATE` | 源码收录至 `skills/phase-03/skill-market-moving-average-width-scanning` |
| `LSY-03` | `TS-LSY03-002` | 板块群体性口袋支点共振扫描 SKILL | [`skill-sector-group-pocket-pivot`](https://github.com/quantskills/skill-sector-group-pocket-pivot) | `PRIVATE` | 源码收录至 `skills/phase-03/skill-sector-group-pocket-pivot` |
| `LSY-03` | `TS-LSY03-004` | Panda Data × DeepSeek Harness：面向智能体的数据分析插件构建 | [`pandaai-dsh-plugins`](https://github.com/quantskills/pandaai-dsh-plugins) | `PRIVATE` | 源码收录至 `skills/phase-03/pandaai-dsh-plugins` |
| `LSY-03` | `TS-LSY03-006` | 期货波动压缩识别模块 | [`future-volatility-compression`](https://github.com/quantskills/future-volatility-compression) | `PRIVATE` | 源码收录至 `skills/phase-03/future-volatility-compression` |
| `LSY-03` | `TS-LSY03-008` | 因子衰退预警与动态再平衡 SKILL | [`skill-factor-health-monitor`](https://github.com/quantskills/skill-factor-health-monitor) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-009` | 多因子组合强化学习权重优化 SKILL | [`skill-factor-rl-weighting`](https://github.com/quantskills/skill-factor-rl-weighting) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-010` | 龙头战法复盘skill | [`skill-dragon-head-hunter`](https://github.com/quantskills/skill-dragon-head-hunter) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-011` | A2A多agent智囊团 | [`agent-investor-roundtable`](https://github.com/quantskills/agent-investor-roundtable) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-012` | 大学生情绪skill | [`skill-student-index`](https://github.com/quantskills/skill-student-index) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-017` | 跨市场公司事件雷达 Agent —— 统一汇总 A 股定增解禁、业绩披露与港美股分红、财报、会议、IR 公司事件，生成每日事件看板与风险提示 | [`agent-cross-market-event-radar`](https://github.com/quantskills/agent-cross-market-event-radar) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-021` | 交易心理与行为金融诊断 SKILL —— 自动拉取交易记录并识别处置效应、过度交易、追涨杀跌等行为偏差的诊断工具 | [`skill-trading-behavior-diagnostics`](https://github.com/quantskills/skill-trading-behavior-diagnostics) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-024` | 视频转文字Skill（video-to-text） | [`skill-video-2-text`](https://github.com/quantskills/skill-video-2-text) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-033` | agent-model-drift-sentinel —— 模型漂移哨兵。给已经上线的因子/策略做体检和死因判定，只回答一个问题：这个模型现在还能不能用？如果不能，是它坏了，还是市场变了？ | [`agent-quant-failure-triage`](https://github.com/quantskills/agent-quant-failure-triage) | `PUBLIC` | 外链索引 |
| `LSY-03` | `TS-LSY03-036` | 市场风格自适应策略切换 Agent | [`agent-market-style-adaptive`](https://github.com/quantskills/agent-market-style-adaptive) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019D6818A` | 期货成交成本校准：回测费用与成交回执能否对得上 | [`futures-cost-calibration-ag-im-rb`](https://github.com/quantskills/futures-cost-calibration-ag-im-rb) | `PRIVATE` | 源码收录至 `skills/phase-04/q01-futures-cost-calibration` |
| `LSY-04` | `TS2026101917DAC1` | 换月规则怎样影响CTA的真实收益与风险 | [`skill-q2-roll-cta`](https://github.com/quantskills/skill-q2-roll-cta) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS202610195CA54A` | 分钟级日内信号在延迟和成本后还能保留多少价值 | [`minute-signal-vwap-study`](https://github.com/quantskills/minute-signal-vwap-study) | `PRIVATE` | 源码收录至 `skills/phase-04/q03-minute-signal-vwap-study` |
| `LSY-04` | `TS2026101923EAF4` | 席位信号相对简单CTA是否有额外交易价值 | [`skill-q4-seat-alpha`](https://github.com/quantskills/skill-q4-seat-alpha) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019C31BB9` | 交割与制度事件能否形成有用的前置风险规则 | [`skill-delivery-regime-risk`](https://github.com/quantskills/skill-delivery-regime-risk) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019EBFAB2` | CTA组合的风险预算能否改善扣费后的表现 | [`skill-q6-risk-budget`](https://github.com/quantskills/skill-q6-risk-budget) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019B2758A` | 期货策略放大资金后在哪里失效 | [`skill-futures-capacity-boundary`](https://github.com/quantskills/skill-futures-capacity-boundary) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019645533` | 漂移预警触发降权或重训到底有没有净收益 | [`skill-factor-drift-closure`](https://github.com/quantskills/skill-factor-drift-closure) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019BD0F1B` | AI交易员在异常数据和重复请求下是否守住交易约束 | [`skill-constraint-stress-test`](https://github.com/quantskills/skill-constraint-stress-test) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS202610193FE946` | JEV盯盘条件与历史回放的语义能否一致 | [`skill-jev-history-replay`](https://github.com/quantskills/skill-jev-history-replay) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019F993EB` | 跨市场传导在时间对齐后还能否形成可执行信号 | [`skill-cross-market-executable-signal`](https://github.com/quantskills/skill-cross-market-executable-signal) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261022853347` | 国债期货CTD、IRR与净基差研究 | [`agent-cfe-ctd-irr`](https://github.com/quantskills/agent-cfe-ctd-irr) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261020DA2A09` | 把主观交易观点转成可检验规则 | [`skill-opinion-to-ruler`](https://github.com/quantskills/skill-opinion-to-ruler) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019A03274` | CTA参数共享、品种分组与新市场泛化 | [`skill-cta-parameter-generalization`](https://github.com/quantskills/skill-cta-parameter-generalization) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261019D68A62` | 策略降权、退役与再激活规则是否优于持续持有 | [`skill-strategy-lifecycle`](https://github.com/quantskills/skill-strategy-lifecycle) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS20261020847B3A` | 红队Agent主动寻找策略失效反例 | [`agent-strategy-red-team`](https://github.com/quantskills/agent-strategy-red-team) | `PUBLIC` | 外链索引 |
| `LSY-04` | `TS202610202DD6E0` | 提示词和工作流迭代的稳定性与回归测试 | [`skill-prompt-workflow-regression`](https://github.com/quantskills/skill-prompt-workflow-regression) | `PUBLIC` | 外链索引 |

## 3. 安全脱敏与体量瘦身记录

入库前对全部 48 项本地收录源码执行了自动化清洗与多轮正则安全扫描：

1. **敏感文件与硬编码凭据清理**：
   - 移除所有 `.env` / `.env.*` / `.pem` / `.key` 文件及嵌套 `.git/`、`__MACOSX/`、`.idea/`、`__pycache__/` 等缓存目录。
   - 对 3 处脚本/参考文档中的明文手机号/演示密码占位（`phase-02/skill-equity-nature-mapper`、`phase-02/skill-preferred-stock-monitor`、`phase-04/e17-ai-research-compute-scaling`）统一改为环境变量注入或脱敏示例占位。
   - 复扫确认 0 条 API Key、0 条私钥块、0 条明文手机号/密码、0 个 `.env`、0 个嵌套 `.git`。
2. **大体积二进制与原始数据缓存瘦身**：
   - 移除超限演示视频、压缩包副本、超过 5 MB 的单个二进制/模型/回测全量导出文件及超过 1 MB 的 `.parquet` 缓存。
   - 清理 `phase-04/q11-pta-iv-position-sizing` 中的 1,555 个原始期权行情压缩缓存与 `phase-04/q27-causal-trend-denoising-cta` 中的 `gold/evidence/` + `gold/data/`（82.66 MB 原始运行缓存），保留全部源码、配置与完整研究报告并附 `DATA_OMITTED.md` 说明。
   - 清洗后全部 48 项源码总计 **2,249 个文件 / 58.01 MB**（单文件均 ≤ 5 MB），支持快速 clone。

## 4. 量枢院五期进度说明

- **量枢院五期（`LSY-05`）**当前处于选题申报阶段（`ENROLLING`），已上线 40 道 `QuantSkills社区` 官方题并已有 25 项认领/立项，计划于 2026-12-17 开工，暂未产生可归档成果。待五期结期验收完成后，可按同等口径补充 `skills/phase-05/` 并运行 `python scripts/sync_honors.py` 更新荣誉榜。
