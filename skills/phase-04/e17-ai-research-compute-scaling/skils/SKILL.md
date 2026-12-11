---
name: panda-evo-marginal-compute
description: 研究"固定工作流追加计算预算的边际收益与停止阈值"的可复跑技能。固定模型/任务/评价集，分档B0-B4扫描，规则判分+真实token成本，输出停止规则与价值验收。被测模型经PandaAI llmx网关真实调用。用于量枢院EVO题目TS2026102003F8DD。
---

# Skill: EVO 追加计算边际收益研究

## 何时使用
当需要在 EVO 平台验证"给 AI 更多推理预算是否物有所值"、寻找停止阈值、且要求固定工作流（不比较组织架构、不做策略搜索）时使用。

## 冻结前提（不可改）
- 被测模型：DeepSeek-V4-Pro（PandaAI llmx 官方网关真实调用，返回ID deepseek-v4-pro-ga-260813），temperature=0；评审模型 DeepSeek Flash
- 任务：T1因子有效性判断 / T2行情论断判断 / T3行情指标抽取
- 评价集：`data/evalset_t*.json`（SHA256 冻结于 `config/frozen_baseline.json`）；25题，seed=42 分层 dev/holdout
- 预算：B0–B4 = 串行精修轮数 1/2/3/4/5（轮1直答、之后回灌上轮答案逐题复核）；阈值 θ=0.02。累计真实token实测严格单调；temperature=0 下独立采样投票已废弃
- 成本：token_mode=real（网关usage精确token），金额网关未提供不编造

## 工作流
1. 校验冻结：`python scripts/hash_freeze.py check`（失败即中止）
2. 真实调用：`export PANDA_LLM_KEY='<key>'` 后 `python src/llmx_client.py runs/evo_real`（key不落盘）
   - 备用网页手跑：`python scripts/make_evo_kit.py` + `evo_workspace/INPUT_SOP.md`
3. 分析：`python src/pipeline_v2.py --mode evo --evo-dir runs/evo_real --out runs/evo_real_v2`
4. 出报告：`python src/report.py --result runs/evo_real_v2/result.json --out reports/report_real.md`
5. 证据包：`python scripts/review_pack.py --result runs/evo_real_v2/result.json`

## 判分规则（规则化，非LLM裁判）
- T1：三选一精确匹配（effective_positive / effective_negative / ineffective）
- T2：true/false 直接判等（6题含3 true+3 false反例；兼容旧版KP要点集合）
- T3：字段数值容差±1%

## 停止验证（dev/holdout）
- θ 在 dev 子集曲线定档，holdout 子集曲线一次性验证是否复现；
- pilot 模式 holdout_ok 强制 False（模拟器输出非真实证据）；真实结论须 EVO 实跑。

## 输出
- 边际收益曲线（含多重复CI）
- 停止档位 + 成本节省 + 准确率代价
- V 建议分（须负责人确认）
- 期货回放等价边界

## 失败边界
- 评价集被改 → 冻结校验中止
- 网关调用失败 → llmx_client 重试3次后抛错，不产出假数据；key 缺失直接拒绝运行
- 输出无法按题号切分 → 如实保留原始输出（判分会失败），不臆造答案
- 样本过小 → CI 过宽，停止判定不稳，需补样本
- 交易执行核验 → 未接入模拟赛，列为边界外；金额单价网关未提供 → 成本以真实token/耗时/轮数表征，不编造金额
