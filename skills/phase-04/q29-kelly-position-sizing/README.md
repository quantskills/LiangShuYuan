# kelly-position-sizing

QuantStudio 题目的平台入口、比赛命令及验收证据见[平台 CLI 与取证流程](references/quantstudio.md)。

固定信号下的仓位规则研究工具：在**不改变买卖信号**的前提下，比较
FR（固定风险）/ VOL（波动率目标）/ K（经典 Kelly）/ FK（分数 Kelly）/
DRK（KL 分布鲁棒 Kelly）五种下注比例规则。

> **只接受真实数据。** 没有 demo 模式，不会生成任何替代数据。
> 缺数据就拒跑（退出码 3），不产出结论。
>
> 仓库里不含任何市场结论，也不含市场数据——数据由使用者提供。

---

## 从本金、净胜率到手数

先按 [输入清单](references/intake.md) 核对账户净值与单笔亏损预算、目标合约及成本、用户策略的交易盈亏。模型自行核对已有和获准查询的数据，关键输入仍缺时只请用户补实际缺项。算完先报结果中的 `quantity`，再说明保证金和限制手数的主要条件。


使用真实冻结配置，输入账户权益、假设净胜率、参考成交价格和单笔压力亏损预算。该入口复用训练快照和账户门控，不会抽样生成新行情。输出同时展示条件胜率和原样本估计。

```bash
python3 scripts/quote_size.py --config assets/config.real.yaml \
    --equity 100000 --win-rate 0.60 --win-rate 0.55 \
    --price 4262 --loss-budget 500 --fraction 0.25
```

`--entry-signal-id` 可替换 `--price` 以选训练期结束后的冻结信号作为历史报价。默认亏损压力为本次训练样本的最大净亏损比例，可用 `--adverse-return 0.02` 加严。输入和输出都是条件估算，最高仓位仍受手续费、合约精度、杠杆和保证金限制。假设净胜率与历史净盈亏分布必须适用于同一套策略，历史最大亏损不能保证是未来上限。

## 0. 解压安装与自检

解压后保留完整的 `kelly-position-sizing/` 目录。若平台支持 Agent Skills，把它放入该平台的技能目录，保持 `SKILL.md`、`scripts/`、`references/` 和 `assets/` 的相对位置。下列命令也能在本地终端直接运行。需要 Python 3.10 或更新版本，以及一个可写的工作目录。安装依赖可用包索引或组织提供的镜像。

在解压出的技能目录中，用同一个 Python 解释器安装依赖并自检。Windows 上可按本机配置用 `py -3` 替换 `python`。

```bash
python -m pip install -r scripts/requirements.txt
python scripts/verify.py
```

完整独立求解器交叉验证可改装 `scripts/requirements-dev.txt`。Linux/macOS 或 Windows 如终端出现编码问题，可启用 Python UTF-8 模式。POSIX Shell 设置 `export PYTHONUTF8=1`，PowerShell 设置 `$env:PYTHONUTF8 = "1"`，然后重跑。

正式研究先复制并填写 `assets/config.research.yaml`。信号、行情、规则和来源文件由收件人提供。若平台没有 Python 执行或文件访问权限，可读取说明和准备输入，将计算交给本地 Python 环境。行情数据服务由收件人在自己的平台授权，压缩包里的脚本读取文件数据。

```bash
python scripts/audit_data.py --config assets/config.research.yaml
# 数据审计 PASS 后执行确认性回测
python scripts/run.py --config assets/config.research.yaml
```

`audit_data.py` 不跑回测，只回答"这份数据能不能用"：时区单调性、重复时点、
行情缺口、标记价是否真与收盘价不同、资金费覆盖、测试区间长度、信号是否在行情内、
合约参数是否齐全。不合格列出修法后退出，省掉一次完整回测的时间。

---

## 0.1 你需要提供什么

放在同一目录下，四个文件：

| 文件 | 必需列 |
|---|---|
| `bars.csv` | `timestamp,open,high,low,close,mark,funding_time,funding_rate` |
| `signals.csv` | `signal_id,generated_at_utc,direction,planned_entry_at_utc,exit_at_utc` |
| `contract.json` | `multiplier,qty_step,min_qty,min_notional,leverage_cap,im_rate,mmr,fee_per_leg` |
| `meta.json` | 数据来源与区间说明 |

配置里把 `strategy.frozen_signals_path` 指向 `signals.csv`，
并把 `sha256sum signals.csv` 的结果填进 `signal_file_sha256`——
**哈希对不上就拒跑**，这是防止"研究过程中悄悄改了信号"的唯一手段。

`mark` 必须是**标记价格**，不是收盘价。强平判定依赖它；两者相同时工具报 `PARTIAL`。

---

## 0.2 工具契约

| 工具**保证** | 工具**不保证** |
|---|---|
| 五式实现正确：19 条回归断言 + 11 条性质测试（随机实例 vs 解析解/SLSQP） | 任何品种、任何时段的结论 |
| 决策时点只用已结算交易，无未来函数（22 条不变量） | 你提供的信号本身有真实边际 |
| 五法共享同一成本/杠杆/保证金/强平/取整口径 | `δ` 的最优标定（只给判据与曲线） |
| 数据不合格即拒跑（退出码 2/3），不产出结论 | 部分强平、交易所社会化/保险基金、分档保证金阶梯 |
| 数值产物逐位可复现（io_index/run.log 含时间戳除外） | 实盘成交质量与滑点真实性 |
| 信号文件哈希锁定，改动即拒跑 | 数据来源声明的真实性（由你负责） |

**明确拒绝做的事**

1. 缺数据时给结论——缺任一来源或哈希即拒跑。
2. 用合成/替代数据凑一个结果——没有这条路径。
3. 杠杆不匹配时宣称某规则更优——等风险匹配默认强制，未匹配结果只标 `raw`。
4. 把"无显著差异"写成"已证明等价"——那需要 TOST，本工具不做。

---

## 0.3 单元测试为什么还有夹具

`scripts/tests/fixtures/` 里有一个夹具生成器。它**不是数据源**：

- `run.py` 不 import 它；产品默认 `research.allow_test_fixture=false` 时，
  Data Gate 会拒绝 `TEST_FIXTURE` 标签与 `fixture/synthetic/test` 来源字符串
- 只用于验证求解器/门控/回放/强平/冻结/δ=0 的正确性——**有已知真值才能判断算得对不对**
- 真实行情没有真值，无法承担这个角色

这两件事不能互相替代：夹具证明"代码没算错"，真实数据才能回答"该下多大仓"。

---

## 0.4 v3.1：对实证链路的修复

这版不是改公式，而是把"公式接进真实回测"的断点补上：

| 旧问题 | 修复 |
|---|---|
| 全仓爆仓把亏损截在保证金，权益与逐笔 `net_pnl` 矛盾 | cross 允许亏穿保证金、权益落到 0，记录 `liquidation_shortfall`/`bankrupt`；isolated 仍按保证金封顶 |
| K 用原始分布、DRK 用分箱，δ=0 时 DRK≠K | 新增 `model_params.kelly_distribution: binned/raw`，K/FK/DRK 同分布；δ=0 在管线层等于 K |
| 测试信号用测试期内已结算交易重估 | `WalkForwardSizer(freeze_at=训练期末)`；测试期不回流 |
| 边际检验用全样本、MDE 未执行 | edge 只用训练期；MDE/required_n 落日志与产物 |
| 等风险匹配不核验；H1 只检 FR | 测试期 5% 核验，>5% 标 `mismatch`；H1 同时检 FR/VOL |
| H3 只看理论 h；`h_theoretical` 被聚合改写 | H3 用 raw 的 `h_executed`/`qty_filled`；`h_theoretical` 保留模型原值，聚合单列 |
| δ/γ 由配置直填 | `experiment.select_hyperparams: true` 时验证期按候选回放选择 |
| schema 合法但缺 `slippage_bps` 会 KeyError | `slippage_bps` 进 required；缺失退出码 2 |
| 真实数据也硬写"合成/逐仓" | `conclusion.md`/`data_audit.md` 按 `data_label`/`margin_mode` 条件渲染 |

新增配置项：

| 字段 | 默认 | 说明 |
|---|---|---|
| `research.allow_test_fixture` | `false` | 仅测试夹具显式置 `true`；真实研究保持 `false` |
| `model_params.kelly_distribution` | `"binned"` | `binned`：K/FK/DRK 同分布；`raw`：仅诊断 |
| `experiment.select_hyperparams` | `true` | 验证期按 `*_candidates` 回放选 δ/γ |

---

## 1. 环境

```bash
python3 -V                                  # 需要 >= 3.10
pip install -r scripts/requirements.txt     # 4 个运行时依赖
```

| 包 | 必需 | 用途 |
|---|---|---|
| numpy, pandas, PyYAML, jsonschema | ✅ | 全部运行时依赖 |
| scipy | 可选 | 仅 2 项"独立求解器交叉验证"测试；未装自动 SKIP |

测试套件零额外依赖（自带极简断言器，不需要 pytest）。

---

## 2. 自检

```bash
python3 scripts/verify.py                  # 环境 + 59 条测试 + 失败边界（约 25 秒）
python3 scripts/verify.py --quick          # 只跑环境与最快一组
python3 scripts/verify.py --data ~/mydata --config assets/config.research.yaml
                                           # 追加：用你的数据跑端到端 + 复现性
```

自检**不覆盖**真实行情适配本身——那需要你的数据。`verify.py` 会打印你信号文件的
sha256，方便填进配置。

---

## 3. 输入输出

每次运行写 `outputs/<run>/io_index.json`：

```json
{"generated_at_utc": "...", "command": "...", "python": "3.12.3",
 "inputs":  [{"path": "...", "sha256": "...", "bytes": 0}],
 "outputs": [{"path": "...", "sha256": "...", "bytes": 0}]}
```

判定可复跑的最低标准：同一 `inputs` 哈希集合重跑，数值产物（trades/equity/metrics/delta/robustness）哈希集合不变；`io_index.json`/`run.log` 含运行时间戳，不参与逐位比较。

核心产物：`research_protocol.md`、`data_audit.md`、`model_spec.md`、`config.yaml`（记录实际生效的 δ/γ）、`trades.csv`、`equity_curve.csv`、`metrics.csv`、`delta_curve.csv`、`robustness_report.md`、`conclusion.md`、`io_index.json`、`baseline_lock.json`（`--freeze-baseline`）、`delta_curve.meta.json`、`run.log`。

训练样本及参数可查 `training_manifest.json`、`params_snapshot.json`。
`events.csv` 和 `ledger_reconciliation.json` 可核对费用、资金费和权益，
`matching_calibration.csv`、`matching_audit.csv` 和 `cost_stress.csv` 记录匹配与压力场景。

验证和测试采用独立空仓账户及 UTC 半开区间。首笔开仓前保留权益快照，末笔持仓按区间末可得标记价估值。
输入的 bar 时间为开盘标签，mark 为该 bar 的收盘标记价。开盘存量估值使用上一根 mark。
资金费按 bar 录入时，默认在同 bar 开仓后、收盘退出前结算。需核对数据源与合约事件次序。
逐信号执行风险使用全部信号，拒单和零仓计零。重叠持仓的匹配结果仅供诊断。

---

## 4. 冻结基线

```bash
python3 scripts/run.py --config ... --freeze-baseline   # 写入 baseline_lock.json
python3 scripts/run.py --config ...                     # 自动比对并记入 conclusion.md
```

`baseline_lock.json` 保存 FR/VOL 原始规则、数据及代码哈希、训练快照和保留期表现。
`comparison_lock.json` 保存验证选定的参数与实际执行风险匹配比例。改变研究配置时使用新输出目录，
可把原始基线锁复制到新目录核验。输入或基线漂移会返回失败，旧锁保持原样。

---

## 5. 文件结构

```
kelly-position-sizing/
├── SKILL.md                 工具说明书（Agent 入口）
├── README.md                本文件
├── LICENSE                  MIT + 免责声明
├── references/
│   ├── math-model.md        公式、求解器伪代码、门控、强平、聚合
│   ├── data-contract.md     输入契约、输出列、io_index、baseline_lock
│   └── evaluation.md        三道前置门槛、等风险匹配、结论语言
├── assets/
│   ├── config.research.yaml 真实数据研究配置（填完才能跑）
│   └── schema/config.schema.json
└── scripts/
    ├── audit_data.py        数据审计（不回测）
    ├── verify.py            自检
    ├── run.py               主程序
    ├── make_dist.sh         打可分发包
    ├── sizing/              models / risk / engine / sizer / estimator /
    │                        robustness / markdown / report / checks
    └── tests/
        ├── test_math.py     19 条回归断言（文档算例）
        ├── test_properties.py 11 条性质测试（随机实例）
        ├── test_pipeline.py 22 条不变量断言
        └── fixtures/        测试夹具（产品永不调用）
```

---

## 6. 实现承诺与已知边界

**做对了的**（有测试锁定）

- 五式实现正确：19 条回归断言锁定文档算例（防文档-实现漂移）；
  11 条性质测试覆盖缩放不变、置换不变、闭式解一致、SLSQP 独立求解器对齐；
  22 条管线不变量覆盖全仓强平账务、训练期末冻结、δ=0=K、schema fail-closed、
  H3 执行口径、等风险匹配核验——共 59 条测试。
- 决策时点只用已结算交易，含 purge/embargo；测试期从训练期末冻结。
- 数值产物（trades/equity/metrics/delta/robustness）逐位一致；
  `io_index.json`/`run.log` 含时间戳，不参与逐位比较。
- 门控三层分离，缩仓只生效一次，聚合约束独立，`h_theoretical` 保留原始模型值。
- 数据不合规即拒跑，不产出任何结论。

**明确没做的**（不要以为是默认具备）

- **不连接任何交易所，不下单**。`allow_live_orders` 在 schema 里是 `const: false`。
  本工具是研究/审计工具，不是执行系统。
- 不支持多策略/多资产联合风险预算（超出范围）。
- cross 强平按账户权益判定，可亏穿保证金并记录 `liquidation_shortfall`；
  只做 bar 收盘 mark 的近似，bar 内强平路径标记 `liquidation_unverified`；
  部分强平、交易所社会化/保险基金、分档保证金阶梯未实现。isolated 亏损以保证金为限。
- 区块长度（`blocks=5`）是配置项而非估计值；趋势策略上应加长并做敏感性。
- `δ` 标定用渐近近似 `(k-1)/(2n)`，是量级起点不是最优解；工具会同时给出
  `delta_crit` 与稳健判据，判据不通过就写"不稳健"。
- 数据来源声明（5 个 `*_source` 字符串）只是你的断言，工具无法验证远端可达性。

---

## 7. 常见失败与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 退出码 2 | 配置 schema 不过 / 缺来源 / 缺哈希 | 按报错行修 `config.research.yaml` |
| 退出码 3 | 输入文件缺失 | 检查四个文件是否同目录、路径是否相对项目根 |
| `Data Gate: FAIL` | 哈希不符、重复 ID、direction 越界、行情结构错 | 看 `run.log` 与 `audit_data.py` 输出 |
| `Data Gate: PARTIAL` | 缺口、mark≡close、资金费覆盖不足 | 可跑，但局限会写进 `data_audit.md` |
| `metrics.csv` 为空 | 测试段无成交 | 检查 `final_test_interval` 与 `min_train_trades` |
| `gate_binding_rate` 接近 1 | 硬约束覆盖了所有模型 | 五法已无区分度，先放松约束或改研究问题 |
| `delta_crit` 小于标定值 | 样本太小 / 箱数过多 | 减少箱数或加长训练窗口，并声明不稳健 |

---

## 8. 分发

```bash
bash scripts/make_dist.sh ~/out     # 约 84KB，自动排除产物与缓存，打印 sha256
```

接收方：解包 → `pip install -r scripts/requirements.txt` → `python3 scripts/verify.py`。
看不到 `PASS` 就别往下跑。
