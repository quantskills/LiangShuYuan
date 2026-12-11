# 贡献指南

财报红旗探测器做的是**硬规则判定**，不是评分。任何改动都必须维持下面这些信条，否则不会被合并。

## 设计信条（改动必须维持）

| 信条 | 含义 |
| --- | --- |
| 🕰 时点正确 | 只使用决策日之前已公告的财报（`announcement_date <= as_of`），杜绝未来函数 |
| 🚦 三态旗标 | `true` / `false` / `null`；缺失证据永远是 `null`，绝不填 `0` |
| 🔒 覆盖率 fail-closed | 证据覆盖率 < `coverage_min` 一律判为 `insufficient_data`，而不是「低风险」 |
| 📅 新鲜度 fail-closed | 最新可见年报落后 `as_of` 超过 `max_evidence_age_years` 同样判为 `insufficient_data` |
| 🏦 金融业排除 | 银行 / 保险 / 证券等返回 `not_applicable`，不硬套工业规则 |
| 🎛 阈值集中 | 全部阈值集中在 `config/rules.yaml`，代码中不存在魔法数字 |

另外三条工程约束：

- **确定性**：相同输入必须产生相同输出；不得引入随机性、当前时间依赖或隐式网络调用。
- **可审计**：输出必须能追溯到公告日期、数据集版本、规则版本与规则配置哈希。
- **契约稳定**：JSON / Parquet 字段属于公开契约（当前 schema `1.3.0`），改动需同步更新 `production/`、`references/` 与 `CHANGELOG.md`。

## 明确不做的事

- ❌ 不做投资建议，不做收益承诺。
- ❌ 不用模拟 / 合成数据冒充真实策略表现。
- ❌ 不用未来财报，不做前视偏差优化。
- ❌ 不把 `null` 当成 `false`，不把 `insufficient_data` 当成 `low`。

## 欢迎的贡献

- 新的会计红旗规则（附口径说明、阈值依据与边界测试）。
- 现有规则的边界用例、反例与回归测试。
- PandaData 字段口径、缓存与节流行为的修正。
- `references/` 与 `config/rules.yaml` 的口径澄清与注释。
- 报告渲染器（`scripts/report.py`）的确定性改进。

## 硬性规则

- 测试**不得**访问真实网络；provider 相关测试一律使用 fixture（见 `tests/conftest.py`）。
- 凭证只从环境变量读取，绝不写入文件、日志或测试夹具。
- 不提交 API key、token、账号信息或任何私有数据。
- 阈值不写进代码：一律放进 `config/rules.yaml`，并同步 `accounting_red_flags/config.py` 中的版本字段。

## 本地校验

改动提交前请本地跑完整校验，CI 会用同样的命令：

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
node scripts/validate-qsh-form.mjs SKILL.md
```

离线 fixture 冒烟（CI 同样会跑）：

```bash
python scripts/build.py --as-of 20251231 --all-a --provider fixture \
  --json-output output/ci-fixture.json
python scripts/validate.py output/ci-fixture.json
```

## 提交信息

沿用仓库现有风格（Conventional Commits，描述用中文）：

```text
feat: 新增可读报告渲染器
fix: 修正覆盖率边界判定
docs: 补充数据源边界说明
```

## Pull Request 检查清单

- [ ] `python -m pytest -q` 全部通过。
- [ ] `node scripts/validate-qsh-form.mjs SKILL.md` 通过。
- [ ] 离线 fixture 冒烟通过。
- [ ] 新增规则附边界测试；修改规则附回归测试。
- [ ] 阈值改动只发生在 `config/rules.yaml`。
- [ ] 影响输出契约时，同步更新 `production/`、`references/` 与 `CHANGELOG.md`。
- [ ] 没有网络调用、密钥、私有数据或投资建议类表述。

## 免责声明

本项目仅用于研究与教育，不代表任何官方立场，也不构成投资建议。
