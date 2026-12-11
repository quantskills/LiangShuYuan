---
name: alpha-health-monitor
description: 持续检查已上线 Alpha 生产结果的时效、完整性、结构、分布、覆盖率、信号数量和版本一致性。
---
# Alpha 生产健康监控

`scripts/monitor.py` 接收调用方已经取得的生产结果行，不访问数据源、不计算因子、不回测，也不做 IC 或衰减分析。

## Entrypoint

```python
from alpha_health_monitor.scripts.monitor import run

report = run(rows, config)
```

每行至少包含 `alpha_name`、`version`、`data_date`、`asset_id`、`factor_value`、`signal`。`signal` 是非空字符串或整数，布尔值不合法。默认以报告模式处理行级坏数据并生成告警；需要在入口直接拒绝坏批次时使用 `strict_input=True` 或直接调用 `validate_input(rows)`。`validate_input([])` 始终报错；监控 `run([], config)` 只有在提供 `alpha_name`、`version`、`expected_data_date`、`due_at` 时才进入未产出/逾期检查。

## Checks

- 输入字段、空值、日期、有限数值和可选时间戳类型。
- 时效：`as_of`、`max_age_days`、`expected_data_date`。
- 完整性：必填字段、`expected_row_count`、`expected_assets`。
- 重复：Alpha、版本、日期、资产组合键。
- 覆盖率：`min_coverage`、`universe_size` 或 `expected_assets`。
- 分布漂移：均值 z-score 和可选标准差比率区间。
- 版本、信号枚举、信号数量和混合 Alpha 检查。

## Alert lifecycle

`state_path` 可持久化告警台账。`records` 的 `dedupe_key` 只由 alpha、version、data_date、anomaly_type、scope 组成，不含轮询 `observation_id`；同一记录的 `observation_id` 独立幂等计数，重复观测不会重复计数。`incidents` 使用 alpha、version、anomaly_type、scope 跨日期跟踪连续异常。只有同一 alpha/version/date 的完整健康检查才会恢复该日期记录；更晚日期只会将旧记录标为 `superseded` 并重置 incident streak，不声称旧日期坏批次已修复。等级只升不降。次数升级使用 `escalate_after`；可选 `escalate_after_seconds` 按 `first_seen_at` 到当前检查时间升级，记录同时给出 `duration_seconds`。

## Output

```python
from alpha_health_monitor.scripts.monitor import write_json, write_parquet

write_json(report, "report.json")
write_parquet(report, "report.parquet")
```

Parquet 需要 `pandas` 与 `pyarrow` 或 `fastparquet`；未安装时会抛出 `ParquetUnavailable`，JSON 输出仍可用。`audit_path` 会追加 JSONL 审计事件。

详细字段见 `references/api_guide.md`，可运行示例见 `demo/run_demo.py`。

## Baseline And Runner

```python
from alpha_health_monitor.scripts.baseline import load_baseline, register_baseline
from alpha_health_monitor.scripts.runner import run_cycles, run_once

entry = register_baseline(history_batches, "my_alpha", "v1", "baseline_registry.json")
entry = load_baseline("baseline_registry.json", "my_alpha", "v1")
report = run_once("manifest.json")
reports = run_cycles("manifest.json", cycles=3)
```

`register_baseline` 只接受调用方提供的生产结果历史；按批次/日期先统计行数、活跃信号数和分位数，再聚合 mean/median，并保留 `history_total_rows`、数据范围、来源、schema、统计和登记版本。相同 alpha/version 不可原地覆盖，更新请登记新版本。`run` 可用 `registry_path` 读取登记基线，健康历史只用于 runner 滚动趋势，不写回登记基线。

`runner` manifest 必须包含 `alpha_name`、`version`、`expected_data_date`、`due_at`、`input_path`；输入支持 JSON/JSONL/Parquet，缺文件转为未产出监控。默认字段别名兼容 `trade_date/factor_name/data_version/ts_code|symbol/factor_value/signal/update_time`，也可用 `field_map` 显式指定。`--once` 是默认模式，`--cycles N` 有限运行；常驻轮询必须显式 `--watch`，并用 SIGINT 停止。watch 内存只保留最近有限报告，完整过程在 `audit.jsonl`，最近 N 次精简 metrics 另存 `health_trend.json`。

同一 state/audit/registry/runner 输出目录只允许一个写者；模块使用 `common.locking.exclusive_lock(path)`，调用方仍需避免多个生产进程同时写同一目标。

## BUILD delivery adapter

监控报告完成后可通过独立适配器写入本地 BUILD Parquet：

```python
from alpha_health_monitor.scripts.production import export_build_result, query_results

export_build_result(report, "数据库.parquet", {
    "build_name": "local-alpha-health",
    "result_type": "health_summary",
    "result_value": 1.0,
    "data_version": "alpha-health-build.v1",
    "update_time": report["checked_at"],
    "alpha_name": report["alpha_name"],
    "alpha_version": report["version"],
    "trade_date": report["metrics"]["latest_data_date"],
})
rows = query_results("数据库.parquet", {"alpha_version": "v1"})
```

实现位于 `alpha_health_monitor/production/`，查询接口只读、只支持白名单等值过滤，不导入监控、runner、SDK 或网络客户端。本适配器只服务本 Skill 的健康摘要表：`result_type` 固定为 `health_summary`，`target_id` 固定为 `health_summary`，因此每个 `alpha_name`/`alpha_version`/`trade_date` 只有一行；重导出会按稳定键更新该行。`result_json` 保留完整 `alerts`、`recoveries`、`trend` 和 `source_markers`。`data_version` 是 BUILD 数据契约字段，不代替独立的 Alpha 版本。未提供 `build_id` 时使用 `alpha_health_monitor`，它只是本地 build id，不是有效的正式生产编号；适配器不会自行补造生产日期。样例数据库由 `demo/alpha_delivery.py` 或显式导出脚本生成到 `alpha_health_monitor/production/数据库.parquet`，不手写二进制。
