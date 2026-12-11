# demo.mp4 录制说明（3–5 分钟）

## 录前准备

```powershell
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"
cd 作业\skill-disclosure-calendar\开发产物
```

## 推荐镜头

1. **0:00–0:30** 打开 `SKILL.md` / `skill.yml`，说明工具定位（披露日历 + 预告一致性）
2. **0:30–1:30** 运行 `python scripts/test.py`，展示 17/17 passed
3. **1:30–3:00** 运行 `python scripts/build.py`（或 `跑通演示.ps1`），展示 summary（8090 行级）
4. **3:00–4:00** 运行 `python scripts/validate_build.py`，打开 `生产产物/sample_dashboard.html`，指中文状态标签与 attention 样本
5. **4:00–5:00** 打开 `references/quality_evidence.md`，点出古井贡酒 outside_range / 金力泰延期 68 天

## 输出

把录屏保存为：`开发产物/demo.mp4`
