# 跑通演示说明

BUILD 规则要求提供跑通演示。规则版打分无需联网，直接运行即可跑通：

```powershell
cd 开发产物
powershell -ExecutionPolicy Bypass -File .\跑通演示.ps1
```

脚本会依次执行：

1. `python scripts/test.py` —— 23 项离线测试（规则方向/优先级/数据源/输入校验/生产 schema）
2. `python scripts/build.py` —— 全量公告数据（142 条）→ 写入 `生产产物/数据库.parquet` + `sample_dashboard.html`
3. `python scripts/validate_build.py` —— 生产产物验收（schema/主键/方向枚举/分数范围）

跑通后可见：

- `生产产物/数据库.parquet`：142 行 LLM 版最终口径，与 CSV 同源（利好 38 / 利空 9 / 中性 95）
- `生产产物/sample_dashboard.html`：利好 Top15 + 利空 Top15 + 方向分布（涨红跌绿）
- `生产产物/公告LLM打分表_20260919.csv`：LLM 版 142 条（DeepSeek-V4-pro 逐条读正文，离线跑，证据）

如需录屏 demo.mp4，建议录上述三步（test PASS → build 写盘 → validate OK）。
