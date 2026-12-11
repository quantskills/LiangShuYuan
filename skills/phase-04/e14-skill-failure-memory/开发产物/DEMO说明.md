# skill-failure-memory · DEMO 说明

本 skill **无外部数据源、无需账号、无需网络**，三步跑通。

## 三步跑通

```bash
cd 开发产物
python scripts/test.py              # 1. 32 项离线测试全绿
python scripts/build.py             # 2. 跑对照实验，生成生产产物
python scripts/validate_build.py    # 3. 校验生产产物
```

或一键执行（PowerShell）：

```powershell
powershell -ExecutionPolicy Bypass -File 开发产物\跑通演示.ps1
```

## 预期输出

### test.py（32/32 passed）

```
PASS test_space_size
PASS test_space_reproducible
...
PASS test_production_parquet_if_present
32/32 passed
```

### build.py（对照实验 + 误拒测试）

```
对照实验（主口径趋势市）：
  no_memory:    duplicate_rate=0.1525, avg_discoveries=6.0
  with_memory:  duplicate_rate=0.0,    avg_discoveries=7.74
四条件稳健性：
  趋势市 +1.74 / 震荡市 +1.48 / 熊市 +1.46 / 全市场 +1.56（重复率均降 0）
误拒测试：
  conditional_memory: H001 保留（不误拒）
  global_memory:      H001 误拒
```

### 生产产物

- `生产产物/数据库.parquet`（400 行）
- `生产产物/实验摘要.json`
- `生产产物/sample_dashboard.html`（浏览器打开可见六维对比卡片）

## 依赖

`pip install pandas pyarrow`（Python 3.10+）
