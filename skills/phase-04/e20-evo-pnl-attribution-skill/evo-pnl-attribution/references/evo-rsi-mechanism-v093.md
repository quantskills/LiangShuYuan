# RSI 多轮开发、交易机制与价值复核

在同一冻结开发合约上检验共享 RSI 退出阈值的干预。源码入口为 `task2_evo_rsi_mechanism_v093.py`。EVO 隔离作业使用含 v0.9.2 读取与参数核对函数的单文件入口 `task2_evo_rsi_mechanism_v093_r5.py`，继续读取冻结运行包和原版。项目根为只读挂载，作业产物写入独立输出目录。EVO 普通模式通过官方 `run_python_script` 调用入口，省略 `task_dir`，平台要求时逐次批准。同一执行标识顺序运行，等待当前回执再继续。开始新的研究时保存 `task2_v093_rsi_study_plan.json`：

```json
{
  "execution_id": "task2_v093_rsi_five_round_development",
  "rounds": 5
}
```

这个 RSI 案例允许 1 至 7 轮，每轮最多一个未试阈值。样本与可试值固定，五轮的上限可改；研究 ID 在首次调用前固定，改计划时新建 ID。每轮对照相同的冻结原版。历史数据的范围固定为 A2511.DCE 的 224 个开发交易日。其他策略须定义并验证自己的源码规则、成交配对和比较口径。

从 Skill 目录可重新构建同一单文件入口：

```sh
python3 scripts/build_evo_rsi_mechanism.py task2_evo_rsi_mechanism_v093_r5.py
```

## 每轮顺序

1. 开发作者读取 `awaiting_proposal` 的 `context_path`。从源码独立解释两侧条件，提交 `input_sha256`、`feedback_receipt_sha256`、`declared_change`、`replacement_line`、`exit_claims` 和 `fill_predictions`。首轮反馈哈希为 `null`。余下各轮用 `previous_receipt_sha256`，其中的实际参数、实际退出证据及分项用于下一条假设。
2. 从 `awaiting_independent_review` 取 `review_input_path`、`review_input_sha256` 和 `review_relpath`。独立 EVO 会话只从这个包含原版和候选源码的包判断开平方向，提交 `{"input_sha256": "...", "exit_claims": {"long": {"comparison": ">", "trigger_change": "...", "line": 55}, "short": {"comparison": "<", "trigger_change": "...", "line": 59}}}`。此处只示意字段；具体行号、比较符与变化以输入源码为准。作者同样提交两侧 `exit_claims`，省略 `line`。两方用 `wider` 或 `narrower` 描述保持 RSI 不动时触发区间的变化。
3. 静态检查对照代码 AST 和阈值中点；任一解释出错即生成 `needs_correction` 和失败角色，保留原稿及引擎零次的回执。按新 `attempt` 由 EVO 重交，已锁定候选值时沿用同一数值。审查必须先通过才启动回放。用新的普通会话做独立源码审查，每次审查只交源码包。退修有上限，恢复时保留回执。
4. 一次有效回放写出计算事实和完整成交反馈。按相同方向及入场成交日配对，保留订单意图和实际退出成交的序号与日期。作者对每侧预先提交 `exit_changes` 或 `no_exit_changes`，以同入口的已平仓交易对验证有无退出日变化。未配对、未平仓和证据不足单列。同一意图日条件为真只表示与规则相容。其他信号、持仓路径和撮合也可能影响实际退出。
5. 每轮回执报告参数、机制、成交与账目。下一轮输入包含上轮回执哈希、净盈亏与经济分项、按侧退出计数、变化配对及完整成交反馈索引。EVO 读取实际反馈后选择下一个未试值；任何方向的新试验仍相对冻结原版。

## 价值判断

回测前明确这次比较服务的决定。回测后写出旧决策、观察后采用的决定、以基线为参照的差值、哪笔成交与哪项账目驱动差异，以及样本、成本、持仓与执行边界。只有开发证据时，可以筛出值得继续研究或应淘汰的阈值。正式采纳需满足独立验证与覆盖规则。可靠负结果同样要写清阻止了哪个错误解释或改动。

正式保留集在本入口禁用，历史已归档的验证可用于复核旧决定。流程复用与策略收益使用各自的证据。实际平台输入、回执、成交和版本应可交叉核对。
