# Alpha-A2 首板低开低吸因子

## 概述

Alpha-A2 是一个基于 A 股首板股票低开低吸效应的量化因子策略。

**核心逻辑：**
- **T-1 日**：股票首次涨停（近 20 交易日无涨停），即"首板"
- **T 日（trade_date）**：开盘低开 3%-4%（相对前收盘），以开盘价买入
- **T+1 日**：开盘价卖出

**因子设计：**
- `factor_value` = T 日低开幅度 ∈ [-4%, -3%]
- `score` = 横截面百分位评分（越接近 -3.5% 得分越高）
- `signal` = `buy`（满足低吸条件）/ `hold`

---

## 目录结构

```
alpha-a2-first-limit-up-with-low-open/
├── alpha-a2/
│   ├── scripts/
│   │   ├── factor.py      # 因子计算脚本
│   │   ├── backtest.py    # 回测评估脚本
│   │   └── validate.py    # 三层沙漏验证脚本
│   ├── references/
│   │   └── data_guide.md  # 数据说明文档
│   ├── SKILL.md           # Agent Skill 定义
│   └── skill.json
├── alpha-a2-production/
│   ├── SKILL.md           # 生产 Skill 定义
│   └── database.parquet   # 因子结果文件
└── README.md
```

---

## 环境配置

### 依赖安装

```bash
pip install pandas numpy panda_data
```

### 环境变量

使用前需设置数据 API 认证信息：

```bash
export PANDA_DATA_USERNAME="your_username"
export PANDA_DATA_PASSWORD="your_password"
```

---

## 使用方法

### 1. 因子计算

计算指定日期范围的因子信号：

```bash
python alpha-a2/scripts/factor.py --start_date 20250101 --end_date 20260601
```

指定输出路径：

```bash
python alpha-a2/scripts/factor.py --start_date 20250101 --end_date 20260601
    --output ./alpha-a2-production/database.parquet
```

**输出字段说明：**

| 字段 | 类型 | 说明 |
|------|------|------|
| trade_date | string | 信号确认日（T 日，即低开日），格式 YYYYMMDD |
| as_of_date | string | 因子值确认日（与 trade_date 一致，即 T 日），格式 YYYYMMDD |
| asset_type | string | 固定为 `stock` |
| ts_code | string | 股票代码，如 `000001.SZ` |
| factor_id | string | 固定为 `A2` |
| factor_name | string | 固定为 `首板低开低吸` |
| factor_value | float | T 日低开幅度，取值范围 [-0.04, -0.03] |
| rank | float | 横截面排名，同日内 1 为最高（buy 信号），hold 信号为 NaN |
| score | float | 横截面百分位评分 0-100，越接近 -3.5% 得分越高 |
| signal | string | `buy`（满足低吸条件）/ `hold` |
| data_version | string | 数据版本，格式 `v{YYYYMMDD}` |
| update_time | string | 结果生成时间，格式 `YYYY-MM-DD HH:MM:SS` |

### 2. 因子回测

```bash
python alpha-a2/scripts/backtest.py --start_date 20250101 --end_date 20251231
```

**回测指标：**
- IC / Rank IC / ICIR
- 分层收益（按低开幅度分 5 层）
- 多空收益
- 最大回撤
- 年度统计

### 3. 三层沙漏验证

```bash
python alpha-a2/scripts/validate.py
```

**验证流程：**

1. **第一层：未来函数检查** — 程序化检测（破坏未来数据验证一致性）
2. **第二层：过拟合检查** — 参数敏感性测试，目标区间均收益 > 0 硬性通过
3. **第三层：样本外验证** — 训练集 20180101-20211231 vs 测试集 20220101-20241231，样本外均收益 > 0 硬性通过

---

## 过滤规则

| 过滤项 | 条件 |
|--------|------|
| ST 股票 | 排除 |
| 科创板（688） | 排除 |
| 北交所（8xx/4xx） | 排除 |
| 停牌股票 | 排除 |
| 零成交股票 | 排除 |
| 上市不足 20 交易日 | 排除 |
| 近 20 交易日有涨停 | 排除（非首板） |
| 低开幅度不在 [-4%, -3%] | hold |

---

## 手续费

- 印花税：千分之一（0.1%），仅卖出时收取
- 佣金/手续费：万分之三（0.03%），双边收取
- **双边合计：0.16%**（买入 0.03% + 卖出 0.03% + 0.1% 印花税）

---

## 数据来源

使用 `panda_data` API 获取：
- 日线行情（开盘价、收盘价、涨停价、交易状态等）
- 交易日历

---

## 注意事项

1. `trade_date=T`（低开日），记录的是 T-1 日首板、T 日低开的股票
2. `factor_value` 在 **T 日开盘后**即可确认（使用 T 日开盘价和前收盘价）
3. 因子信号在 **T 日收盘后**生成，生产 agent 应在 T 日收盘后读取信号
4. 实际买入发生在 T 日开盘时，卖出发生在 T+1 日开盘时
5. 禁止在 agent 调用时重新计算因子或拉取原始行情

---

## 许可

内部量化研究项目
