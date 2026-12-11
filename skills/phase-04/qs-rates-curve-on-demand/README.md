# rates-curve-on-demand

按需诊断**完整中债国债 YTM 密集曲线**（通常 505 个节点、0–50Y）与最近发布日变化，并把曲线情景表达为**真实月份** TS/TF/T/TL 国债期货的两腿/三腿条件结构：官方月份篮子 → 逐券报价与条款 → 简化单期模型 IRR 选候选 CTD → 剩余期限/修正久期/每手 DV01 → 标准化签名配比。

只做只读研究：不读取账户、不下单、不建历史库/服务、不预测行情。**无预算时不编仓位**，只给总绝对 DV01 归一化后的带符号比例。

- 版本：**v1.0.0**
- 运行环境：Python **3.10+**，仅标准库（`urllib`/`json`/`csv`/`math`/`statistics`），不需要 pip 安装
- 数据来源：中债（曲线）、中金所（实际月份日行情、官方可交割券与 CF）、货币网（逐券报价与条款）三家官方公开 HTTP

## 它输出什么

| 层次 | 内容 |
|---|---|
| 单日完整曲线 | 505 节点形态：端到端利差、区段斜率（bp/年）、1bp 容差下的拐点/倒挂、低于容差的细微反转 |
| 最近变化（全节点） | 上移/下移/容差内节点数、最大/最小变动及位置、期限加权平均、分段（含"两端不动但中段独立变化"） |
| 合约层 | 按最新可用官方日行情每产品成交量选出的**真实月份**（非连续合约）；官方篮子与 CF |
| 候选 CTD | 逐券真实净价/YTM/起息日/到期日/付息频率 → 含期间票息的简化 ACT/365 单期 IRR → 可用子集内最大 IRR |
| 风险 | CTD 实际剩余期限、修正久期、每 100 面值 DV01、每手 DV01（TS 面值 200 万元，其余 100 万元） |
| 条件结构 | 两腿（陡/平）与三腿（蝶式）的 DV01 中性比例；三腿**连续标准化比例**可同时线性斜率中性（整数预算解需显式 `--eps-slope` 才约束斜率残差）；正反条件与最近实际 CTD 节点变动的延续/反转关系 |
| 明确不做的 | 预设 CTD、用曲线值顶替个券成交价、以 2/5/10/30 名义期限当久期、伪造同步、编造预算/保证金/手数 |

## 安装

包结构（zip 根目录即 Skill 目录）：

```
rates-curve-on-demand/
├── SKILL.md          # Skill 声明与使用规程
├── README.md
├── METHODS.md        # 公式、口径与限制
├── rates_curve.py    # 主入口（官方日收盘层级）
├── fetch_rates.py    # 官方 HTTP 取数与来源记录
├── dense_curve.py    # 完整密集曲线诊断
├── ctd_on_demand.py  # 逐券 IRR → 候选 CTD → 每手 DV01
├── curve_tool.py     # 债券现金流/久期/DV01 与硬约束求解
├── reference/        # 2026-11-04 真实合约规格样本（非最新保证）
├── tests/            # 95 项标准库单元/集成检查
└── docs/             # 含日期的真实结果示例
```

发布包下载：<https://github.com/zccajpe/rates-curve-on-demand/releases/download/v1.0.0/rates-curve-on-demand-v1.0.0.zip>

### 1) QuantStudio 平台内安装（推荐）

1. 下载并解压 zip，得到目录 `rates-curve-on-demand/`（其下直接有 `SKILL.md`）。
2. 把整个 `rates-curve-on-demand/` 放入**当前平台工作区的 `quantskills-drafts/`**（prepare 要求草稿位于该目录下）。
3. 打开平台已有的 **Skill 创作**对话，请它 **prepare** 该相对目录（例如 `quantskills-drafts/rates-curve-on-demand`）。
4. 检查 prepare 结果后点击 **确认生成**，Skill 即出现在会话可用列表中。

> 本次验证采用现有的 Skill 创作 / prepare / 确认生成流程；本包不附带任何平台配置或凭据。

### 2) 普通 Agent Skills 目录安装

把解压得到的 `rates-curve-on-demand/` 整个目录放进你的 Agent 的 skills 目录即可（不同 Agent 目录名不同，例如 `~/.claude/skills/` 或自定义 `<AGENT_SKILLS_DIR>/`），要求最终路径形如：

```
<AGENT_SKILLS_DIR>/rates-curve-on-demand/SKILL.md
```

Skill 不向自身安装目录写数据；所有输出写到运行时的 `--output-dir`。

## 调用

```bash
# SKILL_DIR = 本包解压后的 rates-curve-on-demand 目录；OUT = 当前工作区里的一次运行输出目录
SKILL_DIR=/path/to/rates-curve-on-demand
OUT=./output/run-$(date +%Y%m%d)

# 按需抓取（最新可用官方日行情 + 最新可用中债曲线）
python3 -B "$SKILL_DIR/rates_curve.py" --output-dir "$OUT"

# 指定真实月份（默认按最新可用官方日行情每产品成交量最大者自动选月）
python3 -B "$SKILL_DIR/rates_curve.py" --output-dir "$OUT" \
  --contracts TS2612,TF2612,T2612,TL2612

# 当次刷新的合约规格（PandaData get_future_detail 真实响应，含交割窗口）
python3 -B "$SKILL_DIR/rates_curve.py" --output-dir "$OUT" \
  --contract-specs ./specs/future_detail_2026-11-05.json

# 已保存真实快照回放（其下有 data/ 与 raw/），标题会标注"回放、非最新"
python3 -B "$SKILL_DIR/rates_curve.py" --no-fetch \
  --input-dir ./saved_snapshot --output-dir "$OUT"

# 显式预算才做整数硬约束求解（必须同时给 eps-net 与 max-lots；斜率容差可选）
python3 -B "$SKILL_DIR/rates_curve.py" --output-dir "$OUT" \
  --budget-yuan-bp 2000 --eps-net 1 --max-lots 50 --eps-slope 0.5

python3 -B "$SKILL_DIR/rates_curve.py" --help
```

`--output-dir` 必填，且必须是可写工作区目录（不能是 Skill 安装目录）。没有预算时只输出标准化比例；无解是有效结果，不会放宽约束。

### 输出文件

- `OUT/raw/`：本轮官方响应原文与来源元数据（CSV 保留原始字节并识别 UTF-8/GB18030）
- `OUT/data/`：临时归一化表
- `OUT/snapshot/`：`rates_curve_<date>.json`（完整精度）、`.md`（简明报告）、`.svg`（全曲线双面板）、`ctd_candidates_*.csv`、`contract_risk_*.csv`、`structures_*.json`

## 可选的平台能力（不随包提供）

- **PandaData MCP**：可取当次真实合约规格 `get_future_detail`；当官方日收盘与个券报价日期不同步时，可用 `get_future_min` 取同日窄范围真实分钟行做分层编排（见 `SKILL.md`「分钟线分层编排」与 `docs/EXAMPLE_2026-11-05.md`）。包本身不包含该 SDK、账号或凭据。
- **期货对冲方法论 Skill**（如 futures-hedgecraft）：用于保证金、移仓、压力测试等更广的对冲审查；本包不依赖它即可运行。

## 已知数据限制（务必与结论同读）

- 中债曲线是**日频发布**的官方拟合曲线，不是逐券成交、也没有日内报价时刻；当日未发布时使用最近可用发布日，并如实标注。
- 中金所日行情是**收盘后**文件；当日未返回时不得用旧文件冒充最新（脚本有限回溯并逐次记录失败）。
- 货币网逐券报价各有自己的 `showDate`。个券日期 ≠ 期货收盘日时**不计算跨日 IRR**，该候选明确排除；同日不同时间允许形成结构，但仍属混合快照，**不称实时同步或全篮子确认**。
- 篮子券缺报价或缺条款时，只声称"**可用子集内最高模型 IRR**"，并给出可用/篮子数与逐券排除原因。
- IRR 是简化单期 ACT/365 模型统计量，不是可执行套利收益；交割窗口首日只是显式假设（不称保守）。可执行买卖价、深度、滑点、保证金与账户余量未知时保持 `null`、`trade_ready=false`。

## 验证

包内 95 项检查（标准库，不需要网络或模型）：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$SKILL_DIR" \
  python3 -B -m unittest discover -s "$SKILL_DIR/tests" -v
```

`tests/` 共 95 项：`tests/test_curve_tool.py` 48 项、`tests/test_portfolio.py` 20 项、`tests/test_on_demand.py` 27 项。

## 示例

`docs/EXAMPLE_2026-11-05.md` + `docs/example_curve_2026-11-05.svg`：以 2026-11-04 官方曲线（对比 11-03）与 2026-11-05 10:02 盘中分钟线＋同日逐券报价的真实结果为例。**示例是定格的历史快照，不是实时行情，也不构成投资建议。**

## 授权

本仓库未随包附带开源许可证文件；使用、修改与再分发请先与仓库所有者确认。
