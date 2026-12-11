# skill-equity-nature-mapper · 股权性质分类地图

第二期作业标黄任务（A 股公司行为扩展，2 星）。

## 目录

```text
skill-equity-nature-mapper/
├── README.md
├── 开发产物/
│   ├── SKILL.md
│   ├── skill.json
│   ├── DEMO说明.md
│   ├── scripts/build.py
│   ├── scripts/test.py
│   └── references/api_guide.md
└── 生产产物/
    ├── SKILL.md
    └── 数据库.parquet
```

## 快速开始

```powershell
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"

cd 开发产物
python scripts/test.py
python scripts/build.py
```

## 核心能力

1. 拉取 A 股股权性质（作业接口名 `get_stock_equity_nature`）
2. 标准化为 `company_nature` + `nature_group` 分类地图
3. 落地 `生产产物/数据库.parquet`，供 agent 直接读取
