# DEMO 说明

## 如何跑通演示

### 1. 设置凭证（PowerShell）

```powershell
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"
```

### 2. 跑离线测试（不联网，验证核心逻辑）

```powershell
cd 开发产物
python scripts/test.py
```

预期输出：`24/24 passed`。

### 3. 跑生产（联网：拉数 + 识别 + 回测 + 落盘）

```powershell
cd 开发产物
python scripts/run_production.py --start 20260501 --end 20260914
```

产出（在 `生产产物/`）：
- `数据库.parquet`：个股席位识别结果
- `sample_dashboard.html`：席位识别看板（机构/游资净买榜）
- `回测报告.html` / `回测报告.txt`：策略回测报告

### 4. 单独验证席位识别

```powershell
python scripts/seat_identify.py
```

## 预期结果摘要

- 席位识别：机构专用 → 机构；深股通 → 北向；中信溧阳路 → 著名游资(S)；华鑫上海 → 量化。
- 回测：龙虎榜上榜股未来收益整体为负（异动后均值回归），著名游资净买相对机构净买有正超额。
