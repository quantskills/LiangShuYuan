# get_stock_litigation_arbitration 接口契约

**核实版本：** `panda-data==0.0.12`（PyPI wheel SHA256: `b657a17daed0a11794e85e37e0d917ce42c77516fea7af0fc8977d54674b75b8`）  
**支持范围：** `panda-data>=0.0.12,<0.1`  
**目标端点：** `/stock/getStockLitigationArbitrationData`  
**SDK 源码位置：** `panda_data/readers/market_reference_reader.py`  
**顶层导出状态（0.0.12）：** 未导出


## 认证与运行

先运行 `scripts/query_litigation_arbitration.py --check-only`。该模式只检查 SDK 版本、函数解析、签名、端点以及布尔认证状态；不调用登录、不提交凭据、不访问网络。

真实查询必须显式传入 `--authorize-login`，否则适配器在 SDK 查询前停止。适配器随后调用 SDK 官方的 `panda_data.init_token()`。只有用户明确授权提交凭据后才运行登录。

`--auth-persistence` 支持：

- `ephemeral`（默认）：如果运行前没有内存或磁盘认证状态，在成功、空结果和异常路径结束时调用 `panda_data.auth_manager.clear_auth()`，并核验本次生成的认证文件已删除。若运行前已存在持久化认证文件，则拒绝覆盖或删除。
- `keep`：沿用 SDK 行为，将加密凭据保存在 SDK 的 `user.json`，供后续自动登录。只有用户明确要求持久化时使用。

凭据来源优先级：

1. `--username` 和 `--base-url` 可覆盖非敏感连接信息；脚本不提供密码命令行参数。
2. 专用进程环境：`PANDA_DATA_USERNAME`、`PANDA_DATA_PASSWORD`、`PANDA_DATA_BASE_URL`。
3. SDK 兼容环境：`DEFAULT_USERNAME`、`DEFAULT_PASSWORD`、`JAVA_SERVICE_BASE_URL`。
4. 交互式终端隐藏提示密码。

自动化调用应通过进程级秘密注入凭据并传入 `--non-interactive`。不要把密码写进 shell 命令、Skill、测试 fixture、输出文件或日志。列出帮助或执行本地参数校验不会登录；仅在目标函数、版本和签名检查通过后提交凭据。

默认服务根地址为 `http://pandadata.pandaaiquant.com`。错误必须区分：

- 缺少凭据或账号状态无效；
- DNS、连接、超时、代理或 VPN 网络故障；
- 登录成功但目标端点返回 404/410 或已废弃；
- 端点正常返回空 DataFrame；
- 正常返回数据。

## 函数签名

```python
get_stock_litigation_arbitration(
    start_date: str = None,
    end_date: str = None,
    symbol: str | list[str] | None = None,
    lawsuit_type: str | list[str] | None = None,
    fields: str | list[str] | None = None,
    **kwargs,
) -> pandas.DataFrame
```

### 参数约束

| 参数 | 类型 | 约束 |
|------|------|------|
| `start_date` | `str` | **必填**（尽管签名有默认值，0.0.12 函数体要求非空）。`YYYYMMDD` 或 `YYYY-MM-DD`。 |
| `end_date` | `str` | **必填**，同上。 |
| `symbol` | `str \| list[str] \| None` | 可选。证券代码，如 `000001.SZ`。 |
| `lawsuit_type` | `str \| list[str] \| None` | 可选。见下方诉讼类型表。 |
| `fields` | `str \| list[str] \| None` | 可选。SDK 自动补入 `symbol` 和 `info_date`。 |
| `**kwargs` | — | **不接受扩展参数**。SDK 拒绝所有未知关键字。 |

### 日期要求

- 两个日期参数**均必填**（适配器在本地校验，提前报错）
- 接受 `YYYYMMDD` 或 `YYYY-MM-DD` 格式
- 适配器本地规范化为 `YYYYMMDD`
- 开始日期不得晚于结束日期

## 诉讼类型枚举

| 代码 | 含义 |
|------|------|
| `CI` | 民事诉讼 |
| `AD` | 行政诉讼 |
| `CR` | 刑事诉讼 |
| `AR` | 仲裁 |

## 返回字段（20 个）

| # | 字段 | 类型 | 含义 |
|---|------|------|------|
| 1 | `symbol` | str | 证券代码 |
| 2 | `name` | str | 证券简称 |
| 3 | `info_date` | str/int/null | 公告日期；服务端或 DataFrame 可能返回字符串、整数或空值 |
| 4 | `lawsuit_type` | str | 诉讼类型（CI/AD/CR/AR） |
| 5 | `filing_date` | str/int/null | 起诉日期 |
| 6 | `case_summary` | str | 案件摘要 |
| 7 | `case_intro` | str | 案件简介 |
| 8 | `case_progress` | str | 案件进展 |
| 9 | `involved_amount` | float | 涉案金额，单位：元 |
| 10 | `currency_code` | str | 货币代码 |
| 11 | `plaintiff` | str | 原告方 |
| 12 | `defendant` | str | 被告方 |
| 13 | `first_court` | str | 一审受理法院 |
| 14 | `first_judgment_date` | str/int/null | 一审判决日期 |
| 15 | `is_appeal_flg` | int/str/null | 是否上诉：`1`=是, `0`=否, `2`=不排除；保留 SDK 原始类型 |
| 16 | `appellant_type` | str | 上诉方：`P`=原告, `D`=被告, `TP`=其他 |
| 17 | `second_court` | str | 二审受理法院 |
| 18 | `second_judgment_date` | str/int/null | 二审判决日期 |
| 19 | `judgment_content` | str | 判决或仲裁内容 |
| 20 | `remark` | str | 备注 |

### 字段注意事项

- 适配器不能假设服务端永远返回全部 20 个字段
- 指定 `fields` 时，SDK 自动补入 `symbol` 和 `info_date`
- skill 默认请求全部字段以确保分析证据充分
- 缺失字段时保留原始列，分析仅讨论实际存在的字段并报告 schema 差异
- 金额和币种缺失时保持未知，不替换为零
- 不自动进行币种换算
- 输出信封用 `result_status=success-data|success-empty` 区分有数据与空结果，用 `schema_status=expected|drift`、`missing_expected_columns`、`extra_columns` 和 `column_dtypes` 显式报告字段漂移

## 数据质量约束

- **无稳定 `case_id`**：案件关联只能基于多字段证据（案件编号出现在文本中、symbol+lawsuit_type+规范化的原被告+非空法院字段匹配），无法保证完全准确
- **单一接口**：不含公司市值、净资产、保险覆盖或会计计提信息，不能单凭涉案金额量化财务影响
- **不保存历史快照**：变化检测限单次查询结果内的多条披露，不能识别两次独立查询之间的新增或删除

## 本地适配器约定

- 适配器：`scripts/query_litigation_arbitration.py`
- 函数解析顺序：顶层 `panda_data` → `panda_data.readers.market_reference_reader` → 报错
- 版本门禁：运行时检查安装版本，范围外版本停止并报告
- 签名门禁：非基线版本检查 5 个参数名（`start_date`、`end_date`、`symbol`、`lawsuit_type`、`fields`）
- 兼容性标记：`baseline` = 0.0.12 已核实；`compatible_unverified` = 范围兼容但未经全面核实
- 认证：查询前使用官方 `init_token()`；密码仅来自隐藏提示或进程级秘密环境
- 授权门禁：真实查询必须传入 `--authorize-login`；`--check-only` 永不登录或访问端点
- 认证状态：默认 `ephemeral` 并在所有退出路径清理本次认证；`keep` 必须显式选择
- 参数列表：逗号分隔 + 重复传入展平，发现重复值报错
- 输出信封：`endpoint`、`sdk_version`、`compatibility_status`、`resolution_source`、`query`、`result_status`、`schema_status`、字段漂移元数据、`row_count`、`returned_rows`、`truncated`、`columns`、`records`
- 预览截断 ≠ 文件截断：`--rows` 只限制终端输出
- 不依赖工作区 `panda_call.py`

## 候选事件转换

用 `scripts/prepare_panda_candidates.py --input <full-query.json> --output <candidates.json>` 将完整查询信封转换为 `references/panda_candidate_schema.json` 定义的候选集合。

- 拒绝 `truncated=true` 或 `row_count` 与 `records` 数量不一致的输入
- 逐行规范化日期、金额、币种、案号、法院和当事人，保留完整 `raw_record`
- 不自动合并可能相关的行；相同原始行用稳定哈希 ID 加出现次数后缀区分
- 固定输出 `verification_status=candidate-only` 和 `official_source_required=true`
- Panda 不提供逐条官方原文 URL，因此候选不得直接进入研究 bundle 的 `cases[]`、Tier 1/2 来源或评分
