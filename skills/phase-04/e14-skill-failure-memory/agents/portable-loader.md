# skill-failure-memory · 便携加载指南

## 环境要求

- Python 3.10+
- `pip install pandas pyarrow`

无需外部数据、无需账号、无需网络。

## 加载步骤

1. 进入 skill 根目录 `skill-failure-memory/`
2. 安装依赖：`pip install pandas pyarrow`
3. 跑测试：`python 开发产物/scripts/test.py`
4. 跑实验：`python 开发产物/scripts/build.py`
5. 校验产物：`python 开发产物/scripts/validate_build.py`

## 产物位置

- `生产产物/数据库.parquet` — 对照实验明细
- `生产产物/实验摘要.json` — 对照结论
- `生产产物/sample_dashboard.html` — 看板
