# 输入输出与 QuantStudio 运行索引

| 实验 | 原生输入 | 原生工具输出与回执 |
|---|---|---|
| 2025 探索 | [运行指令](platform/2025/INPUT.txt) · [取数指令](platform/2025/INPUT_DATA.txt) | [会话记录](platform/2025/SESSION_RUN_RECORD.json) · [Bash 原生事件](platform/2025/NATIVE_EVENTS.jsonl) · [原生标准输出](platform/2025/NATIVE_STDOUT.txt) |
| 2026 原验证 | [最终执行指令](platform/2026/INPUT_FINAL.txt) · [取数指令](platform/2026/INPUT_DATA.txt) | [会话记录](platform/2026/SESSION_RUN_RECORD.json) · [原生事件](platform/2026/NATIVE_EVENTS.jsonl) · [原生标准输出](platform/2026/OUTPUT.txt) |
| 2026-11-13 交付复跑 | [独立解压执行指令](platform/INPUT_REPLAY.txt) | [会话记录](platform/REPLAY_RUN_RECORD.json) · [原生输入、Bash 调用和工具结果](platform/NATIVE_REPLAY_EVENTS.jsonl) · [复跑日志](platform/REPLAY-VERIFICATION.log) |

交付复跑在 QuantStudio 会话 `session-7e909cbb-f0a0-44fc-b2be-e3a3621fb44e` 实际执行。输入、Bash 调用和结果事件依次为 118457、118773、118774。2026-11-13 13:31:07（北京时间）工具退出码为 0。原生结果正文与复跑日志一致。验证了 1,645 个冻结文件指纹、2,646 条逐日账和 48 档冻结成本结果。2025 年历史会话原生输出保留 `EXIT=0`，另附当时的界面输出快照。

| 核对项 | 文件 |
|---|---|
| 冻结规则及运行 | [复跑入口](workflow/replay.py) · [冻结期货模型](workflow/frozen/ma/ma-trend-filter-iv-hv-2025-20261111/run_backtest.py) · [两手门槛模型](workflow/frozen/ma/ma-trend-two-lot-threshold-20261111/run_backtest.py) · [复跑输入 SHA-256](REPLAY-SHA256SUMS) |
| 行情与合约匹配 | [数据来源和时点](DATA-ALIGNMENT.md) · [2025 选档](results/reference/2025/selection.csv) · [2026 选档](results/reference/2026/selection.csv) · [2025 取数回执索引](platform/2025/pandadata_receipts.json) · [2026 取数回执索引](platform/2026/PANDA_RECEIPTS.json) |
| 收益与成本 | [2025 冻结参考](results/reference/2025/metrics.json) · [2026 冻结参考](results/reference/2026/metrics.json) · [2025 复跑四档指标](results/replay/2025/metrics.json) · [2026 复跑四档指标](results/replay/2026/metrics.json) · [滞后诊断](results/replay/lag-sensitivity.json) |
| 2026 逐日决策 | [固定 10 手](results/replay/2026/FIXED.csv) · [HV](results/replay/2026/HV.csv) · [纯 IV](results/replay/2026/IV.csv) · [HV+IV](results/replay/2026/IV_HV.csv) · [逐日对齐](results/replay/2026/alignment.csv) |
| 整包完整性 | [相对路径 SHA-256](SHA256SUMS) |

`results/reference/` 为原归档输出，`results/replay/` 为本次 QuantStudio 独立解压执行输出。2026 原验证会话还保存了当时扩展研究的原始上下文，本包的复跑入口用于冻结期货比较和滞后诊断。

[限额版输入裁剪说明与原始指纹](PACKAGE.md)。以上交付复跑回执对应完整数据版。

## 50 MB 限额版的 QuantStudio 复跑

[原生输入](platform/LIMITED_INPUT.txt) · [原生输入和工具事件](platform/LIMITED_NATIVE_EVENTS.jsonl) · [原生输出](platform/LIMITED_REPLAY.log) · [执行回执](platform/LIMITED_RUN_RECORD.json)

在 QuantStudio 会话内独立解压执行。工具成功退出。1,645 个复跑输入指纹通过，2,646 条逐日账和 48 组成本结果通过验证。复跑的 23 个输出文件逐字节匹配完整数据版，含 T−3/T−5 诊断。验证标记为 `PTA_50MB_QUANTSTUDIO_REPLAY_OK`。
