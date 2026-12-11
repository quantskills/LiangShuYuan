# Alpha Health Monitor API Guide

## Input

`run(input_data, config=None)` 的正常输入是非空 `list[dict]`。必填字段：

```text
alpha_name: non-empty string
version: non-empty string
data_date: ISO date or datetime
asset_id: non-empty string
factor_value: finite int or float (bool is rejected)
signal: non-empty string or integer; bool is rejected
```

可选字段 `observed_at`、`produced_at` 和 `observation_id` 必须分别是 ISO timestamp、ISO timestamp 和非空字符串。未知字段会被保留并参与 schema 观察。`validate_input([])` 始终抛出 `InputValidationError`；监控 `run([], config)` 仅在 `alpha_name`、`version`、`expected_data_date`、`due_at` 全部提供时允许，用于 `not_produced`/`overdue` 告警。`validate_input(rows, strict=True)` 在首个坏行上抛出 `TypeError` 或 `InputValidationError`；`run` 默认使用报告模式，把坏行转成告警。

## Configuration

| Key | Meaning |
| --- | --- |
| `as_of` | 监控基准日期；默认使用 `checked_at` 或当前 UTC 时间 |
| `checked_at` | 可复现的检查时间；默认当前 UTC 时间 |
| `max_age_days` | 最新 `data_date` 允许的最大年龄；默认 `1`，传 `None` 关闭 |
| `expected_data_date` | 要求最新日期精确匹配的生产日期 |
| `expected_version` | 所有有效行必须使用的版本 |
| `expected_versions` / `registered_versions` | `{alpha_name: version}` 登记版本 |
| `expected_assets` | 期望资产池；同时计算缺失和意外资产 |
| `universe_size` | 没有 `expected_assets` 时的覆盖率分母 |
| `min_coverage` | 覆盖率下限，范围 `0..1` |
| `expected_row_count` | 有效行数期望值 |
| `allowed_signals` | 信号枚举白名单 |
| `active_signals` | 默认 `['buy', 'sell']`，也支持整数信号，如 `[1, -1]` |
| `baseline` | 可含 `mean`、`std`、每日聚合后的 `signal_count`/`active_signal_count`、`universe_size`、`quantiles` |
| `registry_path` | 从不可变 baseline registry 读取当前 alpha/version 基线 |
| `mean_z_threshold` | 均值漂移 z-score 阈值，默认 `3.0` |
| `mean_abs_threshold` | 基线标准差为零时的均值绝对差阈值 |
| `std_ratio_bounds` | `[minimum, maximum]` 标准差比率区间 |
| `quantile_drift_threshold` | 分位数绝对漂移阈值；未配置时为 `max(3 * baseline.std, epsilon)`，零方差使用 epsilon |
| `signal_count_tolerance` / `active_signal_count_tolerance` | count 基线比较容差 |
| `signal_coverage_bounds` | 活跃信号覆盖率 `[minimum, maximum]` |
| `strict_input` | 设为 `true` 时先严格拒绝坏行 |
| `state_path` | 告警状态 JSON 文件，用于跨进程连续异常、升级和恢复 |
| `alert_state` | 不落盘时直接传入的内存状态 |
| `escalate_after` | 连续异常达到该次数后升级，默认 `3` |
| `escalate_after_seconds` | 可选：异常从 `first_seen_at` 持续达到该秒数后升级；未配置时仍只按次数 |
| `escalation_level` | 升级等级，默认 `critical` |
| `audit_path` | 追加审计事件的 JSONL 文件 |

## Report shape

返回对象包含 `health_status`、`batch_status`、`checked_at`、`metrics`、`alerts`、`recoveries`、`trend_report`、`audit_log` 和 `alert_state`。告警包含稳定的 `dedupe_key`、独立的 `observation_key`/`observation_id`、`incident_key`、`anomaly_type`、`alert_level`、`first_seen_at`、`last_seen_at`、`duration_seconds`、`consecutive_count`、`occurrence_count`、`observation_count`、`affected_count` 和建议。

`dedupe_key` 不含 `observation_id`，因此不同轮询不会新增同一 alpha/version/date/type/scope 的 record；重复 observation id 不增加计数。`incident_key` 不含日期，用于跨日期跟踪持续异常。只有同一 alpha/version/date 的完整健康检查会输出 recovery；更晚日期会关闭 incident streak、保留旧 record 为 `superseded`，不宣称旧日期坏批次已修复。等级只升不降，且非 open incident 不向新日期异常继承等级。

常见 `anomaly_type`：`staleness`、`future_data`、`future_timestamp`、`not_produced`、`overdue`、`production_failed`、`production_incomplete`、`completeness`、`null_value`、`type_invalid`、`schema_changed`、`duplicate`、`coverage_low`、`coverage_unexpected`、`distribution_shift`、`quantile_shift`、`signal_count_change`、`version_mismatch`。

## Baseline And Runner

```python
from alpha_health_monitor.scripts.baseline import load_baseline, register_baseline
from alpha_health_monitor.scripts.runner import run_cycles, run_once

register_baseline(history_batches, "alpha", "v1", "baseline_registry.json", source="production")
baseline = load_baseline("baseline_registry.json", "alpha", "v1")
report = run_once("manifest.json")
reports = run_cycles("manifest.json", cycles=3, poll_seconds=0)
```

`register_baseline(history_batches, alpha_name, version, registry_path, ...)` 要求每个历史批次是单一日期，统一用 `parse_date(...).isoformat()`，拒绝重复 alpha/version/date/asset、字段变化和 dtype 变化。行数、活跃信号数和分位数先按日/批次计算，再聚合 mean/median；`history_total_rows` 单独保留。登记版本不可原地覆盖，更新应使用新的 alpha/version。健康历史只可作为趋势输入。

runner manifest 必须有 `alpha_name`、`version`、`expected_data_date`、`due_at`、`input_path`，支持 JSON/JSONL/Parquet；缺文件作为未产出输入，结构化失败/不完整状态作为生产告警。默认别名兼容 `trade_date/factor_name/data_version/ts_code|symbol/factor_value/signal/update_time`，`field_map` 可显式指定 target 到 source，未映射扩展字段会保留以便 schema 漂移检测。`--once` 默认一次，`--cycles N` 有限运行，`--watch` 显式常驻并由 SIGINT 停止。有限 cycles 返回完整报告列表；watch 默认只保留最近一份，可用 `watch_history_limit` 限定 deque。每轮完整写入 `audit.jsonl`，最近 N 次精简 metrics 持久化到 `health_trend.json`。

## Serialization

```python
write_json(report, "report.json")
write_parquet(report, "report.parquet")
```

JSON 使用同目录临时文件替换，避免半写文件。Parquet 输出固定列和 dtype，一行一条告警/恢复记录；无告警时写一条 summary 记录。`historical_baseline_json` 与 `current_value_json` 对所有值统一使用 JSON，包括字符串、整数、浮点数和 null。没有 Parquet 引擎时抛出 `ParquetUnavailable`，不会伪造 `.parquet` 文件。

## Boundary

本 Skill 不读取 PandaAI 凭证，也不向 PandaAI 发请求。数据必须由上游已授权生产管道取得后以标准行传入。同一 state/audit/registry/runner 输出目录只允许一个写者；实现通过 `common.locking.exclusive_lock(path)` 使用 OS 非阻塞锁。

生产监控应由独立 runner 轮询生产结果和 manifest，不应只作为 DAG 成功后的依赖下游。DAG 上游失败会使下游变为 `blocked`；`cache=False` 只防止缓存，不能保证节点一定执行。原始 PandaAI 行情不能映射成 fake Alpha 结果；真实 Alpha 验证必须由负责人提供已上线结果和对应基线。

## BUILD delivery interface

`alpha_health_monitor.scripts.production` re-exports the independent local
storage adapter:

```python
export_build_result(report, output_path, metadata)
query_results(database_path, filters=None)
```

The adapter requires `build_name`, `result_type`, `result_value` (finite
number), `data_version`, and `update_time` in `metadata`; `build_id` defaults
to `alpha_health_monitor` and is explicitly local, not an active formal
production number. This adapter is only the Skill health-summary table:
`result_type` is fixed to `health_summary` and `target_id` is fixed to
`health_summary`, so each Alpha/version/date has one row. Alpha identity
remains separate as `alpha_name` and `alpha_version`. `trade_date` is a
required row identity field (read from metadata or an explicit report date
and never invented). The fixed Parquet columns also include `risk_flag` and
`result_json`; the latter contains the complete original alert/recovery
structure, trend, and source markers as valid JSON.

Writes use the re-exported OS lock, stable-key upsert, and atomic Parquet
replacement. `query_results` is read-only and permits equality filters only
for the published whitelist; it does not import `monitor`, `runner`, an SDK,
or a network client. Report identity and metadata identity must agree; a
conflict is rejected. The sample file is the generated
`alpha_health_monitor/production/数据库.parquet`, not a hand-written binary.
