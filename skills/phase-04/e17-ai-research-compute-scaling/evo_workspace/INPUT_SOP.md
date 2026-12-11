# EVO 网页手动跑 SOP（真实数据来源）

## 目的
用冻结模型 DeepSeek-V4-Pro 跑出 B0–B4 五档真实输出，作为本研究结论的唯一数据来源。
pilot 目录的数字只是管线自检，禁止写入最终报告。

## 主路径（推荐）：llmx 网关程序化真实调用
被测模型经 PandaAI 官方 llmx 网关调用（/v1/chat/completions），key 从环境变量读、不落盘：
```bash
export PANDA_LLM_KEY='<你的网关key>'
python src/llmx_client.py runs/evo_real          # 全跑 3任务×5档
# 或单组：python src/llmx_client.py runs/evo_real T1 B2
```
- 每档 R 轮串行精修（R=1..5）：轮1直答，轮2..R 回灌上轮答案逐题复核；每轮真实记录 usage。
- 产物：`runs/evo_real/manifest.json`（真实清册）+ `<TASK>_<BUDGET>.jsonl`（逐题真实token）+ `_trace.json`（逐轮留痕）。
- 预算档 = 调用轮数，累计真实 token 实测严格单调；temperature=0，非独立采样投票。

## 备用路径：EVO 网页手动跑（网关不可用时）
1. 打开 `evo_workspace/prompts/<TASK>_<BUDGET>.md`，复制「指令」代码块（已改为多轮回灌口径）。
2. 粘贴进 EVO 对话框；B1–B4 需把上一轮答案回灌再发，重复到该档轮数。
3. 按 `【题号】` 切分，逐题录入 `evo_workspace/runs/<run_id>/<TASK>_<BUDGET>.jsonl`，
   每行：{"item_id":"T1-D01","split":"dev","raw_output":"...",
   "call_count":轮数,"compute_units":真实token或null,"output_chars":n,"wall_time_sec":s}。

## 收尾（分析）
```bash
python src/pipeline_v2.py --mode evo --evo-dir runs/evo_real --out runs/evo_real_v2
python src/report.py --result runs/evo_real_v2/result.json --out reports/report_real.md
python scripts/review_pack.py --result runs/evo_real_v2/result.json
```
生成真实边际收益曲线、停止判定、dev定档holdout验证、V 建议与正式报告。

## 诚信红线
- 不得用 pilot 数字冒充真实结果。
- token 为网关 usage 真实值；金额网关未提供，不得编造单价金额。
- 停止阈值 theta 已冻结，不得看完结果后回头改。
