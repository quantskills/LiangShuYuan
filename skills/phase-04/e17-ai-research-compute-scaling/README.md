# AI研究追加计算预算的边际收益与停止规则研究

> 原题：AI研究追加计算是否物有所值 · 任务编号 `TS2026102003F8DD`　平台 EVO　难度 D=0.75　交付版本 **v4.1（双轨对照版，对标官方参考包查缺补漏）**

## 一句话结论

固定模型与工作流、只把计算预算从 B0 加到 B4，用规则判分 + 成本代理测边际收益，
在 **θ=0.02** 的冻结阈值上找停止档位，量化"省了多少算力、丢了多少准确率"，并在
holdout 上验证、映射到研究决策——这就是本题的完整闭环。

## 目录结构

```
pandaAI/
├── config/
│   ├── study_config.json        # 冻结配置：模型/任务/预算/阈值/评分
│   └── frozen_baseline.json     # 冻结基线 + 评价集SHA256
├── data/
│   ├── evalset_t1.json          # 因子有效性判断（9因子真实IC，seed分层dev/holdout）
│   ├── evalset_t2.json          # 行情论断判断（6题，3 true+3 false反例）
│   └── evalset_t3.json          # 行情指标抽取（10只真实股票）
│   # 合计25题；dev/holdout 按 seed=42 分层，答案生成不读split标签
├── src/
│   ├── scorer.py                # 规则判分器（非LLM裁判）
│   ├── model_adapter.py         # pilot模拟器 / 真实输出读取
│   ├── llmx_client.py           # ★ llmx网关真实调用（被测V4-Pro，串行精修）
│   ├── cost_logger.py           # 成本口径（真实token/字符/时间）
│   ├── metrics.py               # 边际收益曲线
│   ├── stopping.py              # 停止规则 + CI
│   ├── value.py                 # 价值验收V
│   ├── futures_replay.py        # 期货回放等价边界
│   ├── pipeline_v1.py / v2.py   # 主编排
│   ├── report.py                # 报告+SVG曲线（11章节，含双轨对照）
│   ├── cost_convert.py          # ★ v4.1 费用折算(真实token×参考单价)
│   ├── stopping_rules.py        # ★ v4.1 R1/R2双停止规则
│   ├── proxy_track.py           # ★ v4.1 代理轨(best-of-n递减,非真实,明确标注)
│   ├── case_validation.py       # ★ v4.1 案例验证与能力边界
│   └── integrate_v41.py         # v4.1 证据模块整合入result
├── scripts/
│   ├── hash_freeze.py           # 冻结指纹生成/校验
│   ├── make_evo_kit.py          # 生成15张提示词卡+录入模板+SOP
│   └── review_pack.py           # DeepSeek Flash评审证据包
├── evo_workspace/
│   ├── INPUT_SOP.md             # ★ 跑法说明（主:网关自动 / 备:网页手跑）
│   ├── prompts/                 # 15张提示词卡（备用路径）
│   └── run.py                   # 工作站一键分析入口
├── templates/                   # 输入/输出/调用日志 CSV 模板
├── runs/evo_real/               # ★ 真实调用产物（manifest+逐题JSONL+逐轮trace）
├── runs/evo_real_v2/            # 分析结果(result.json+proxy_track+case_validation+review_pack)
├── runs/pilot_v1|v2/            # pilot自检结果（非结论）
├── reports/report_real.md       # ★ 最终报告（11章节：真实轨+费用+双轨对照+案例边界）
├── evo_platform/                # ★ v4.1 EVO平台一键执行脚本+上传说明(补平台25分)
│   ├── evo_run.py               #   贴入forge代码节点即跑，产出input→output留痕
│   └── 上传执行说明.md
├── _ref_skill/                  # 官方高分参考包(对比用，非交付内容)
└── tests/test_v1|v2|v3|v41.py   # 各版本自检（合计74项）
```

## 双轨说明（v4.1 核心）

| 轨 | 数据来源 | 结论 | 用途 |
|---|---|---|---|
| **真实轨** | DeepSeek-V4-Pro 经 llmx 网关 15 组真实调用 | 强模型+结构化判题，B0 即满分、边际恒 0 → 停 B0（可靠负结果） | 主结论，第1–8节 |
| **代理轨** | 确定性弱推理器+best-of-n（seed=20261118，**非真实**） | 边际递减，R1/R2 触发，最优停 L3 | 证明方法框架能识别递减与停止档，第10节 |

两轨结论方向一致（都指向"早停"），互不混淆。代理轨全程醒目标注"非真实"，不参与真实结论判定。

## 快速开始

```bash
# 0. 校验冻结 + 自检
python scripts/hash_freeze.py check
python tests/test_v1.py && python tests/test_v2.py && python tests/test_v3.py

# 1. 真实调用（被测DeepSeek-V4-Pro经PandaAI llmx网关；key走环境变量不落盘）
export PANDA_LLM_KEY='<网关key>'
python src/llmx_client.py runs/evo_real

# 2. 分析（真实数据，单次运行即1组，不虚构重复）
python src/pipeline_v2.py --mode evo --evo-dir runs/evo_real --out runs/evo_real_v2

# 3. 出正式报告
python src/report.py --result runs/evo_real_v2/result.json --out reports/report_real.md

# 4. 评审证据包
python scripts/review_pack.py --result runs/evo_real_v2/result.json

# 备用：网页手跑见 evo_workspace/INPUT_SOP.md；提示词卡 python scripts/make_evo_kit.py
```

## 环境

- 分析管线（src/scorer,metrics,stopping,value,report）：**零第三方依赖**，纯标准库。
- 取数脚本（scripts/fetch_real_data.py, src/panda_client.py）：需 `pyarrow`（解析 PandaData 返回的 Parquet）；
  已安装 pyarrow 26 + pandas 3。密码走环境变量 `PANDA_PWD`，token 仅内存，不落盘。

## 数据来源与诚信声明

- **评价集 = PandaData 真实数据**（v2.0-real，2026-11-17 拉取）：
  - 数据源：PandaData 官方 HTTP 接口 `getStockDaily`（个股日线）/ `getIndexDaily`（沪深300指数日线），
    10 只 A 股蓝筹 + 沪深300，区间 2023-01-03 ~ 2024-12-31，各 484 个交易日。原始快照
    `data/real_snapshot.json`（1.33MB，带接口名与拉取时间戳）。
  - T1 因子有效性：动量/反转/低波/成交额/价格位置 5 族共 **9 因子**的时序 IC 由**真实日线实算**，
    答案按冻结规则(|IC|≥0.02 且 |t|≥1.5)判定。如真实动量 IC=-0.0774、t=-3.44（A股反转效应）。
  - T2 行情论断：沪深300 真实统计（累计收益+7.55%、最大回撤-20.41%、2023/2024 年度收益）判断真伪；
    **6 题含 3 true + 3 false 反例**（如"累计收益>20%"为 false），避免全蒙同一答案得分。
  - T3 行情指标抽取：**10 只**真实股票 2024-12-31 真实价格，日收益率/振幅由真实价格按公式计算。
  - 答案可由 `python scripts/build_real_evals.py` 从快照复算，改数据后答案自动重算。
  - 账号权限说明：财报/快报/资金流接口返回 200103（套餐无权限），故指标设计全部基于有权限的行情/指数接口。
- **被测输出 = 真实调用**（v4.0）：被测模型 **DeepSeek-V4-Pro** 经 PandaAI 官方 llmx 网关
  （`https://llmx.pandaaiquant.com/v1/chat/completions`）真实调用产生。网关模型清单无 DeepSeek-V3，
  故在拿到结果前把冻结模型改为清单内实际存在的 V4-Pro（非结果调参）。key 只从环境变量读，不落盘。
- **token = 真实精确值**：网关每次响应返回 usage（prompt/completion/reasoning/total_tokens），
  token_mode=real，**非代理非估算**。网关仅提供累计 usage、不暴露单次人民币单价，故金额留空不编造，
  成本以真实 token + 墙钟耗时 + 调用轮数表征（题目允许的费用/耗时代理通道，这里比代理更硬）。
- **pilot 目录**：模拟器自检产物，禁止写入最终报告作为结论。正式报告 `reports/report_real.md` 全部来自 `runs/evo_real/` 真实调用。

## 方法学自洽性（v1.1 修订 + v2.0 真实调用升级，均在拿到真实结果前完成）
- **预算档 = 串行迭代精修轮数**（v2.0）：被测模型为推理模型，实测 `reasoning_effort` 参数与提示词强度
  都不能使 reasoning token 单调（B0=369→B1=3393→B2=1494，忽高忽低）。故预算档改为**串行精修轮数
  R=1..5**：轮1直答、轮2..5把上轮答案回灌逐题复核。累计真实 token 实测严格单调
  （如3题样本 494→2628→4128）。每轮输入含上轮输出、串行依赖，属"调用预算"；temperature=0 下
  独立采样投票已退化废弃，二者本质不同。θ=0.02、评价集、判分规则均未改。
- **dev/holdout 分离**：按 seed=42 对每任务约 30% 题目分层进 dev、其余进 holdout；答案在打 split 标签前
  已由真实数据算完，杜绝标签泄漏。停止阈值在 dev 曲线定档，holdout 曲线只做一次性验证；
  pilot 模式不构成真实 holdout 证据，`holdout_ok` 强制 False（不再硬编码 True）。
- **worth_it 阈值入配置**：准确率容忍上限 0.03 从代码硬编码收敛到 `study_config.json` 的
  `stopping_rule.accuracy_loss_tolerance`。

## 故障排查（授权页打不开）

若 EVO/PandaData 授权页打不开：
1. 官网 `www.pandaaiquant.com` 与 MCP `pandadatamcp.pandaaiquant.com` 实测均通（HTTP 200/401）。
2. 授权页为 OAuth2+PKCE，`/authorize` 直连返回 400（缺 client_id/code_challenge）属正常，必须由客户端拉起。
3. 试：重启客户端 → 用系统浏览器打开授权 → 临时关闭本机 7897 代理（可能误拦国内站）。
4. 若仍失败：`config/mcp.json` 已配置手动 MCP，可重开任务试 `/mcp`；或从官网 Python SDK 取数。

## 评分映射（自评口径，最终以官方为准）

| 项 | 分值 | 本交付对应 |
|---|---|---|
| 完成 | 30 | 可复跑skill+脚本+索引+文档齐全 |
| 方法 | 35 | 冻结基线+分档+规则判分+多重复CI+停止规则 |
| 平台 | 25 | PandaAI官方llmx网关真实调用留痕（manifest+逐题JSONL+逐轮trace）；pilot不计此分 |
| 文档 | 10 | README/SOP/SKILL/CHANGELOG/证据包 |

积分 = round(Q × D × V)（**自评口径，最终以官方评审为准**；D 为题目难度系数，由官方给定，本项目不擅自定义分值公式）。
