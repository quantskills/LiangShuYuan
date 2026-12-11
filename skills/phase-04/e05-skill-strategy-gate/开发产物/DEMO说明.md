# 策略放行协议 · DEMO 说明

本 skill **无外部数据源、无需账号**，三条命令即可完整跑通，产出一份 20 条案例的门禁体检报告。

## 三步跑通

在 `开发产物/` 目录下依次执行：

```powershell
cd 开发产物
python scripts/test.py            # ① 30 项离线测试，全绿
python scripts/build.py           # ② 生成 parquet + HTML 看板
python scripts/validate_build.py  # ③ 生产产物验收
```

或一键跑通：`powershell -ExecutionPolicy Bypass -File .\跑通演示.ps1`

## 预期结果

- `test.py` → `30/30 passed`
- `build.py` → 写 `生产产物/数据库.parquet`（20 行）+ `sample_dashboard.html`，summary 显示：
  ```
  检出率 10/10 · 漏报 0/4 · 误伤率 0/4 · 修复复检闭环 6/6
  ```
- `validate_build.py` → `OK validate_build rows=20 version=strategy-gate-v2 verdicts={'reject': 10, 'pass': 10}`
- （可选）`python scripts/run_record.py` → 写 `生产产物/平台执行记录.json`（EVO 平台输入输出留痕）
- （可选）`python scripts/sensitivity.py` → 打印 3 处数值断点的敏感性扫描

## 结果怎么看

打开 `生产产物/sample_dashboard.html`，你会看到 20 张卡片：

- **6 张「缺陷」卡片**（红色「拒绝」）→ 每张点开能看到命中哪条规则 + 证据数字
- **4 张「边界缺陷」卡片**（红色「拒绝」）→ 临界缺陷零漏报
- **4 张「正常」卡片**（绿色「放行」）
- **6 张「修复」卡片**（绿色「放行」）→ 证明"缺陷修复后能复检放行"

## 换自己的策略来测

```python
from scripts.gate import gate

my_strategy = {
    "name": "我的策略",
    "signal_time": "T日收盘", "trade_time": "T+1日开盘", "price_used": "open",
    "t_stat": 1.8, "p_value": 0.07, "annual_excess": 0.10,
    "turnover": 3, "cost_per_side": 0.0015,
    "in_sample": 0.12, "oos": 0.09,
    "universe_has_delisted": True, "scaling": "rolling",
}
verdict, findings = gate(my_strategy)
print(verdict)  # reject / pass / insufficient
for f in findings:
    print(f["check"], f["status"], f["evidence"])
```

## 依赖

`pandas` + `pyarrow`（仅 build/validate 用；gate.py 核心引擎纯函数零依赖）。
