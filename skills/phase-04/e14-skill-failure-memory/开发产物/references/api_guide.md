# skill-failure-memory · API 口径

## 类与字段

### Hypothesis（策略假设）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| id | str | ✅ | 唯一标识，如 `H001` |
| name | str | ✅ | 假设名 |
| regime | str | ✅ | 适用市场条件，枚举：趋势市/震荡市/熊市/全市场 |
| true_result | str | ✅ | 上帝视角真相：`valid` / `invalid` |
| fail_regimes | list[str] | ❌ | 条件性失败：该假设在这些 regime 下会失败 |

### FailureRecord（失败证据）

| 字段 | 类型 | 说明 |
|---|---|---|
| hypothesis_id | str | 失败假设 id |
| condition | str | 失败时所处条件（**保留失败适用条件，避免局部失败永久泛化**） |
| evidence | str | 失败证据文本 |
| trial | int | 第几次尝试发现 |

### FailureMemory（记忆库）

| 构造参数 | 取值 | 说明 |
|---|---|---|
| scope | `"conditional"`(默认) / `"global"` | 检索语义：条件感知 / 全局拉黑 |

方法：`record(hyp_id, condition, evidence)`、`is_known_failure(hyp_id, condition)`、`size()`

### RunResult（运行统计）

| 字段 | 类型 | 说明 |
|---|---|---|
| trials | int | 总尝试次数（耗费代理） |
| duplicates | int | 重复尝试已失败假设次数 |
| discoveries | list[str] | 找到的有效假设 id |
| rejected_valid_variants | int | 误拒有价值变体数 |
| duplicate_rate | float | 重复率 = duplicates / trials |

## 函数签名

```python
build_hypothesis_space(seed: int = 42, n: int = 100) -> List[Hypothesis]
run_search(space, condition, budget, use_memory, seed=7, memory_scope="conditional") -> RunResult
run_experiment(space, condition, budget, rounds=50, seed=7) -> Dict
test_variant_rejection() -> Dict
build_experiment_records(space, condition, budget, rounds, seed) -> pd.DataFrame
run(config=None) -> Dict   # build.py 主入口，config={"write": False} 不落盘
```

## 指标口径

| 指标 | 定义 |
|---|---|
| 重复率 duplicate_rate | 重复尝试已失败假设次数 / 总尝试次数 |
| 耗费 cost | 总尝试次数（固定预算下，重复尝试 = 浪费预算） |
| 新有效发现 discoveries | 找到的 `valid` 假设数量 |
| 误拒 rejected_valid_variants | 被「已知失败」过滤掉、但当前条件实为 valid 的假设数 |

## 冻结实验参数

| 参数 | 值 |
|---|---|
| 假设空间 seed | 42 |
| 假设数量 | 100（20% valid / 80% invalid） |
| 实验条件 condition | 趋势市 |
| 预算 budget | 40 次 |
| 轮数 rounds | 50 |
| 随机种子 seed | 7 |
