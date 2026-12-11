# QuantStudio 研究与期货模拟赛取证

研究会话运行冻结信号比较。比赛账户用于独立核对订单、实际成交和账户快照。保存两边的原始输入、状态和回执。以下命令以已安装 QuantStudio 的电脑为例。Windows 可在 PowerShell 按相同参数逐条运行并替换变量语法。

## 从 QuantStudio 运行

准备 Python 3.10+ 和 [运行依赖](../scripts/requirements.txt)。使用真实数据模式、实际合约、冻结信号、退出规则和历史约束。严格模式只在数据审计通过时启动引擎。一次运行使用一个新目录，防止旧基线和旧结果污染本次证据。

```bash
python "$skill/scripts/quantstudio_research.py" prepare \
  --config "$config" --out "$run_dir"
```

在 QuantStudio 源码目录运行以下命令。把 `$run_dir` 设为绝对路径，使用空闲端口。执行前若有产品实例占用启动锁，使用已安装 QuantStudio 自带的 Node 与 DSH 程序启动原有 `quantstudio` profile，传入相同的 `--patch` 和 Web 参数。系统上同名的 `/usr/bin/dsh` 可能是 Distributed Shell。

```bash
node scripts/launch-quantskills.mjs --patch "$run_dir/overlay.yaml" \
  --host 127.0.0.1 --port 32421 --no-open
```

平台加载本技能的[宿主入口](../scripts/quantstudio_research.mjs)，创建普通 QuantStudio 会话，通过宿主进程服务执行审计与引擎，写入 `platform-receipt.json`。引擎运行成功时向会话解析 `io_index.json`、指标和结论路径。命令行打印会话 ID 和运行状态后，可以停止这个专用实例。

```bash
python "$skill/scripts/quantstudio_research.py" verify --out "$run_dir"
```

交付 `request.json`、`platform-receipt.json`、`verification.json`、审计及引擎日志，还有 `research/io_index.json` 所列文件。输入依赖相对路径时用 `--input-root` 指定原配置根。日结算原始响应、历史费表、数据审计等额外证据可用一个或多个 `--evidence` 参数纳入同一份平台哈希。会话回执与计算结果均保存在本次工作目录。对外分发前单独审查数据授权和机器路径。

### 等价历史回放

到期合约或缺失执行接口时，先记录具体原因和证据、合约、历史窗口、冻结信号、统一费用和保证金口径、可比较指标、无法核验的柜台行为。把说明落盘，再在 `prepare` 增加 `--diagnostic --scope "$scope_file"`。准备命令将范围说明的 SHA-256 写入请求，宿主在运行前后核验。证据标记为诊断，保留 `PARTIAL` 和匹配失败状态。已查看的测试区间可用于工程复跑。确认性研究使用事前冻结且独立的新保留区间。

## 期货模拟赛

使用 QuantStudio 官方比赛页连接已有赛事账户。Linux 上可按官方身份流程使用独立 CLI。`$panda_auth` 是自己的 CLI 授权目录。按官方要求安装当前发布版本，授权在官方浏览器页面完成。

```bash
npm install --global @chongqingliangyunzhijing/contest-cli
panda --version
PANDA_TRADE_HOME="$panda_auth" panda login
python "$skill/scripts/panda_contest.py" probe --cli "$panda_js" \
  --auth-home "$panda_auth" --state "$contest_state" --symbol "$contract" --out "$before_dir"
```

比赛可交易的合约和账户约束以官方 CLI 及比赛工作台为准。操作者可在平台预演并确认待核验的模拟赛订单。提交后使用平台记录的计划 ID 和比赛交易日进行核对，其中 `$contest_state` 为当前 QuantStudio 比赛的 `state.json`。有多笔业务活动时，保留逐笔回执和分项费用，逐项说明账户净变动的归属。

```bash
python "$skill/scripts/panda_contest.py" reconcile --cli "$panda_js" \
  --auth-home "$panda_auth" --state "$contest_state" --symbol "$contract" \
  --plan-id "$plan_id" --trade-day "$trade_day" \
  --before "$before_dir/contest-evidence.json" --out "$after_dir"
```

其中 `$panda_js` 指向全局 npm 包内的 `bin/panda.js`，包目录可通过 `npm root --global` 找到。直接用官方 CLI 冻结计划时，用 `--remote-plan` 读取柜台计划，`--state` 可省略。对账脚本通过操作号及唯一委托号连接赛事委托和成交，校验账户、合约、方向、开平和手数，按柜台游标读取成交并报告成交均价与回执可见的实收费用。提供事前账户快照时，另报告保证金、冻结资金、可用资金和权益的观察差额，并在同一交易日用当日费用增量核对逐笔成交费用。账户差额可能同时受其他交易和估值变动影响，手续费比对为空表示证据缺失。回执缺项、游标重复、达到查询上限或对账失败时保留失败证据。账户凭据放在授权目录，对外仅分享脱敏证据。

国内期货同一合约的手续费、保证金或结算规则若在研究期间变化，须验证按交易日及开平类型计费的实现。目前内核接受每次运行一组固定费率和保证金率。缺少适用规则或无法用单组参数覆盖时，将结果标为情景诊断。

[PandaAI CLI 官方接入指南](https://www.pandaaiquant.com/openapi/v1/agent-install-guide/cli) · [官方比赛入口](https://www.pandaaiquant.com/contest/)
