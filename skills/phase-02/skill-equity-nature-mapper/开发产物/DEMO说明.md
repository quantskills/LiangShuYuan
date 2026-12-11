# demo.mp4 说明

BUILD 规则要求提供 3–5 分钟跑通视频。本目录请自行录制 `demo.mp4`，建议脚本：

1. 展示目录结构（开发产物 / 生产产物）
2. 配置环境变量 `PANDA_DATA_USERNAME` / `PANDA_DATA_PASSWORD`
3. 运行 `python scripts/test.py`，展示全部 PASS
4. 运行 `python scripts/build.py`，展示写入 `生产产物/数据库.parquet`
5. 用 Python 读取 parquet，按 `nature_group` 过滤几条样例

录制完成后把文件放到：

```text
开发产物/demo.mp4
```
