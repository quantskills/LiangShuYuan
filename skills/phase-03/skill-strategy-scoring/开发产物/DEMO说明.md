# 跑通演示说明

BUILD 规则要求提供跑通演示。本 skill 无外部数据源（输入为策略回测指标），无需配置账号，直接运行即可跑通：

```powershell
cd 开发产物
powershell -ExecutionPolicy Bypass -File .\跑通演示.ps1
```

脚本会依次执行：

1. `python scripts/test.py` —— 21 项离线测试（梯度/边界/反例/输入校验/生产 schema）
2. `python scripts/build.py` —— 内置正/负样本 → 写入 `生产产物/数据库.parquet` + `sample_dashboard.html`
3. `python scripts/validate_build.py` —— 生产产物验收（schema/主键/评级枚举/分数范围）

跑通后可见：

- `生产产物/数据库.parquet`：2 行（正样本 B 级 + 负样本 D 级）
- `生产产物/sample_dashboard.html`：六维得分条形图 + 评级分布

如需录屏 demo.mp4，建议录上述三步（test PASS → build 写盘 → validate OK）。
