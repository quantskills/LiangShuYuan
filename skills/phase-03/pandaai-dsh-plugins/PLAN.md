# PandaAI for DeepSeek Harness：首期开发计划

> 状态：`0.1.0` Release Candidate 已完成；官方 MCP OAuth 与外部发布待所有者操作
> 计划版本：0.1（实施结果已回填）
> 制定日期：2026-08-24
> DeepSeek Harness 研究基线：`0.1.1-rc.2`，本地提交 `b150a551b8`
> 目标仓库：`pandaai-dsh-plugins`，独立于 DeepSeek Harness 主仓库

## 0. 实施结果与证据

- 五个功能插件与 PandaAI Suite 已在独立 monorepo 完成，DeepSeek Harness 上游仓库保持未修改。
- 13 个测试文件共 35 项测试通过；覆盖率为 Statements 64.65%、Branches 54.28%、Functions 60.99%、Lines 71.48%。
- 六个包完成 TypeScript strict、构建和 tarball 打包；Suite-only 隔离 profile 的安装、启动、RPC、浏览器 UI、卸载和重装通过。
- Connect/Data 使用模拟 OAuth/MCP 覆盖自动化场景；PandaData SDK 账号登录和 `000001.SZ` 两日行情 live smoke 通过。
- 根工作区与 Suite-only 消费者 profile 的生产依赖审计均为 0 个已知漏洞；已生成 322 组件的许可证清单与 CycloneDX SBOM。
- 唯一功能性外部验收是用户在官方 PandaData 页面完成 MCP OAuth 后运行 `search_methods → get_method_doc → call_pandadata`；脚本账号登录不能替代浏览器 OAuth。
- 最终 Logo、许可证、npm scope、远程仓库、推送、npm 发布与外部部署仍需要项目所有者决定或授权。

## 1. 目标

在一个独立的 PandaAI monorepo 中完成五个可独立安装、独立测试和独立发布的 DeepSeek Harness 第三方插件，并提供一个一键安装的组合包。

首期五个插件是：

1. **PandaAI Connect**：PandaData OAuth 登录、授权和凭证生命周期。
2. **PandaAI Data**：连接 PandaData 官方 MCP，向 DeepSeek Harness 提供完整的数据访问能力。
3. **PandaAI Data View**：提供连接设置、工具调用卡片、金融表格、结果详情和数据导出界面。
4. **PandaAI Experience**：提供 PandaAI Logo、主题、首页、侧边栏及其他品牌体验。
5. **PandaAI Research**：提供可追溯的研究数据集、图表、分析工作区和报告导出底座。

另提供 **PandaAI Suite** 组合包。Suite 不算第六个功能插件，它只负责依赖组合、默认配置和一键安装。

完成后，用户应当能够在不修改 DeepSeek Harness 主仓库的情况下，安装 PandaAI Suite、通过浏览器授权 PandaData、用自然语言查询金融数据，并在 PandaAI 品牌界面中查看、下载和组织研究结果。

## 2. 产品与工程原则

1. 所有普通用户可见的插件名、设置项和页面入口均带有 `PandaAI` 品牌标识。
2. 一个插件承担一个清晰的产品职责；共享代码放在不对用户暴露的内部包中。
3. 插件仓库不直接修改、复制或维护 DeepSeek Harness 主仓库代码。
4. 首期优先使用 DeepSeek Harness 已公开的 Cordis 插件、Bundle Patch、Client Module、Remote、UI Slot、Theme、Credentials、Authorization 和 Spill 扩展点。
5. 如果上游当前没有足够稳定的扩展点，优先在 PandaAI 仓库内增加薄兼容层；只有无法通过插件实现时，才单独提出上游改动建议，不在未批准的情况下修改上游。
6. OAuth 凭证不得进入模型上下文、普通配置文件、前端日志、工具结果或错误详情。
7. 金融结果必须保留数据来源、接口、查询参数、查询时间、数据截止日期和警告信息。
8. 大结果不得无条件塞入对话上下文；模型接收摘要和稳定引用，完整结果由存储或 Spill 层保存。
9. 第一阶段不生成未经数据支持的事实，不把模型推断伪装成 PandaData 返回值，也不提供自动交易或确定性买卖建议。
10. DeepSeek Harness 仍是预发布版本，因此兼容版本必须固定、测试并记录，不使用未经验证的宽泛版本范围。

## 3. 范围边界

### 3.1 首期必须完成

- 五个插件的 Host/Client 代码及独立 Bundle。
- PandaAI Suite 组合 Bundle。
- PandaData OAuth 登录、刷新、重授权、退出和状态查询。
- PandaData 官方远程 MCP 的连接、工具发现和调用。
- PandaData 当前六个元工具的完整可用性。
- 连接设置页、数据工具卡片、金融表格、来源信息和基础下载。
- PandaAI 运行时品牌、主题、首页和入口。
- 研究数据集、图表、CSV/XLSX、Markdown/HTML 报告能力。
- 单元测试、模拟 OAuth/MCP 集成测试、Web 端端到端测试和打包安装测试。
- 中英文 README、安装说明、配置说明、兼容矩阵、安全说明和真实账号验收脚本。

### 3.2 首期暂不包含

- 修改 DeepSeek Harness 官方仓库。
- 浏览器标题、favicon、PWA manifest 等必须重新构建 Web Shell 才能修改的完整白标内容。
- 独立的公司研究、市场复盘、风险雷达、因子实验室和本地数据仓库产品插件。
- 自动交易、券商下单和组合调仓。
- 自建 PandaData 数据代理或保存用户 PandaData 密码。
- 在没有额外授权的情况下向 npm、GitHub 或任何外部环境正式发布。

以上能力可以在首期公共底座之上进入第二阶段，其中完整白标 Web 可以先保留在同一 monorepo 的 `apps/pandaai-web` 中，达到独立部署规模后再决定是否拆仓库。

## 4. 名称与包结构

npm scope 暂用 `@panda-ai`。开发可以使用该暂定名称；正式发布前必须确认 scope 所有权和最终品牌拼写。

| 用户可见名称 | 暂定 npm 包名 | 类型 | 职责 |
| --- | --- | --- | --- |
| PandaAI Connect | `@panda-ai/dsh-connect` | 功能 Bundle | OAuth 与账号连接 |
| PandaAI Data | `@panda-ai/dsh-data` | 功能 Bundle | PandaData MCP 数据访问 |
| PandaAI Data View | `@panda-ai/dsh-data-view` | 功能 Bundle | 设置和数据结果 UI |
| PandaAI Experience | `@panda-ai/dsh-experience` | 功能 Bundle | 品牌与主题体验 |
| PandaAI Research | `@panda-ai/dsh-research` | 功能 Bundle | 研究与报告工作区 |
| PandaAI Suite | `@panda-ai/dsh-suite` | 组合 Bundle | 一键安装五个插件 |
公共构建规则集中在根目录 `build/`，模拟 OAuth/MCP 与装配夹具直接放在相应包的 `tests/` 中。首期没有为了少量共享代码额外发布空壳内部包。

实际目录：

```text
pandaai-dsh-plugins/
├── packages/
│   ├── connect/
│   ├── data/
│   ├── data-view/
│   ├── experience/
│   ├── research/
│   └── suite/
├── build/                    # DSH Host/Client 打包规则
├── scripts/                  # 检查、live smoke、依赖报告与发布打包
├── docs/                     # 安装、配置、架构、兼容、安全与验收
├── PLAN.md
├── README.md
├── README.zh.md
├── package.json
├── pnpm-workspace.yaml
└── tsconfig.base.json
```

每个功能包都有自己的 `package.json`、`dsh.bundle.patch`、Host 入口和需要时的 Client 入口。需要在浏览器加载的包声明 `dsh.client`。内部库不声明 `dsh.bundle`，不会出现在用户插件列表里。

## 5. 依赖关系与运行流程

```text
PandaAI Suite
├── PandaAI Connect
├── PandaAI Data ───────────→ PandaAI Connect
├── PandaAI Data View ──────→ PandaAI Data + Shared UI
├── PandaAI Experience ─────→ Shared UI
└── PandaAI Research ───────→ PandaAI Data + Data View + Shared UI
```

运行时主流程：

```text
用户在 PandaAI 设置页点击连接
  → PandaAI Connect 发起 OAuth 2.1 / PKCE
  → 浏览器完成 PandaData 授权
  → 凭证存入 DSH Credentials
  → PandaAI Data 建立 Streamable HTTP MCP 连接
  → DSH Agent 使用 PandaData 元工具搜索接口并调用数据
  → 完整结果进入结果存储或 Spill
  → PandaAI Data View 展示表格和调用详情
  → PandaAI Research 将多个数据集组织为图表和报告
```

PandaAI Data View、Experience 和 Research 需要同时考虑 Host 与 Client 两侧。Host 负责安全状态、远程接口和持久化，Client 只接收展示所需信息；前端不能获得 refresh token。

## 6. 实施阶段

任务按依赖顺序执行。普通实现困难、测试失败或上游接口变化不构成停止理由；应先诊断、修复或用兼容层解决，并继续推进其他不受影响的任务。

### 阶段 0：仓库与兼容性基线

目标：建立独立 monorepo，并用最小纵向切片证明第三方 Host/Client 插件可以被当前 DSH 安装和运行。

- [x] `FND-01` 初始化独立 Git 仓库、pnpm workspace、TypeScript ESM 严格模式和统一脚本。
- [x] `FND-02` 锁定 Node `^22.19.0 || >=24.0.0`、pnpm `11.19.0` 和首个 DSH 兼容版本。
- [x] `FND-03` 建立共享 TypeScript、构建、测试、格式化和 lint 配置。
- [x] `FND-04` 建立版本变更、打包、许可证检查和 CI 工作流。
- [x] `FND-05` 实现最小外部 `dsh.bundle.patch`，验证 `dsh plugin add`、`--dump-config`、启动和卸载。
- [x] `FND-06` 实现最小 `dsh.client` 模块，验证 Client 动态加载、UI Slot 注册和清理。
- [x] `FND-07` 验证 Host 与 Client Remote 通信、Credentials、Authorization、Spill 和 Theme 扩展点。
- [x] `FND-08` 建立共享构建模块，使上游打包约定集中在一个位置处理。
- [x] `FND-09` 建立可启动的隔离 DSH Web profile 和无真实账号的测试装配。
- [x] `FND-10` 记录首个兼容矩阵和已知限制。

完成标准：从打包产物安装最小 PandaAI 插件后，Host 与 Client 均能加载、显示一个 PandaAI 测试入口、完成一次 Remote 调用，并在卸载后无残留注册。

### 阶段 1：PandaAI Connect

目标：提供可复用且不泄露凭证的 PandaData OAuth 生命周期。

- [x] `CON-01` 定义账号状态、OAuth 会话、凭证引用和可展示错误的公共类型。
- [x] `CON-02` 接入 MCP SDK 的 OAuth Provider、服务发现和 PKCE。
- [x] `CON-03` 根据 PandaData 实际元数据支持客户端注册；如果服务端不要求动态注册，则明确关闭该路径。
- [x] `CON-04` 实现浏览器授权、回调校验、state 校验和一次性 verifier 生命周期。
- [x] `CON-05` 使用 DSH Credentials 保存 token，仅保存授权所必需的数据。
- [x] `CON-06` 实现 token 刷新、并发刷新去重、过期处理和失败后的重新授权状态。
- [x] `CON-07` 实现登录状态、授权范围、重新连接、断开和退出。
- [x] `CON-08` 实现供 Data View 使用的安全 Host RPC；绝不返回 token。
- [x] `CON-09` 对日志、异常和诊断信息增加凭证脱敏测试。
- [x] `CON-10` 使用模拟 OAuth provider/callback 覆盖成功、拒绝、state 错误、过期、刷新、撤销和并发场景。
- [x] `CON-11` 编写配置、安全和故障排查文档。

完成标准：用户可以从 Web 设置页触发授权；Host 能安全保存、刷新和删除凭证；重启后授权状态可恢复；所有模拟 OAuth 生命周期测试通过；模型、Client 和日志均无法读取原始 token。

### 阶段 2：PandaAI Data

目标：达到 WorkBuddy 同等级的 PandaData 官方 MCP 访问能力，并增加 DSH 原生状态、错误和来源信息。

- [x] `DAT-01` 内置可覆盖的官方 MCP 默认地址：`https://pandadatamcp.pandaaiquant.com/mcp`。
- [x] `DAT-02` 复用 PandaAI Connect 的 OAuth Provider 建立 Streamable HTTP MCP 连接。
- [x] `DAT-03` 实现连接状态、健康检查、重连、超时和干净关闭。
- [x] `DAT-04` 发现并注册 PandaData 六个元工具：`auth_status`、`sdk_status`、`list_methods`、`search_methods`、`get_method_doc`、`call_pandadata`。
- [x] `DAT-05` 保留 MCP 工具 schema，处理 schema 更新、服务端错误和协议错误。
- [x] `DAT-06` 加入最小且严格的 Agent 使用说明：先搜索、再读文档、最后调用；不得猜测方法名或参数。
- [x] `DAT-07` 对日期 `YYYYMMDD`、证券代码后缀和 PandaData 特有错误提供可操作提示，但不私自改写有歧义的参数。
- [x] `DAT-08` 定义结果信封：来源服务、工具、方法、参数、查询时间、数据截止时间、警告、摘要和完整结果引用。
- [x] `DAT-09` 将大型文本或 JSON 交给 Spill/结果存储，限制进入模型上下文的内容。
- [x] `DAT-10` 建立内存 MCP 服务，覆盖工具发现、调用、分页或大结果、权限不足、登录过期、超时、断线和服务端 schema 变化。
- [x] `DAT-11` 编写工具目录、模型行为、数据口径和限制文档。

完成标准：在无真实 PandaData 账号时，模拟 MCP 的六个工具及全部错误路径通过；有账号时，可以执行 `search_methods → get_method_doc → call_pandadata` 的真实链路，并显示来源、时间和完整结果引用。

### 阶段 3：PandaAI Data View

目标：让账号连接和金融数据结果在 DSH Web 中可理解、可操作、可追溯。

- [x] `VIEW-01` 注册 PandaAI 设置分区和 PandaAI Data View 设置页。
- [x] `VIEW-02` 实现连接、授权中、已连接、即将过期、需重授权、断开和服务不可用状态。
- [x] `VIEW-03` 为方法搜索、文档查询和数据调用提供专用工具卡片。
- [x] `VIEW-04` 实现 JSON、对象数组和常见 MCP 文本结果的安全结构化解析。
- [x] `VIEW-05` 实现金融数据表格、列类型识别、日期格式化、证券代码展示、空值和数值格式化。
- [x] `VIEW-06` 实现排序、列显隐、结果折叠、长结果提示和基础分页。
- [x] `VIEW-07` 展示数据来源、方法名、参数、查询时间、截止日期、行数、截断和权限警告。
- [x] `VIEW-08` 提供复制、JSON 下载和 CSV 下载。
- [x] `VIEW-09` 对无数据、参数错误、无权限、账号过期、网络失败和解析失败提供专门错误界面。
- [x] `VIEW-10` 未识别的结果安全退化到 DSH 通用工具卡片，不阻断对话。
- [x] `VIEW-11` 覆盖组件、可访问性、主题、超长数据和 Web 生命周期测试。
- [x] `VIEW-12` 编写用户连接、查询、下载和故障排查说明。

完成标准：用户无需查看原始 MCP JSON 即可完成连接并理解结果；表格能处理大结果和异常字段；每份结果均可查看来源和参数并下载；所有注册在插件卸载或会话结束时正确清理。

### 阶段 4：PandaAI Experience

目标：在不重建 DSH Web Shell 的前提下，形成一致且可卸载的 PandaAI 运行时品牌体验。

- [x] `EXP-01` 定义 PandaAI 设计令牌、浅色主题、深色主题和系统主题映射。
- [x] `EXP-02` 注册 PandaAI 开发标记、名称、侧边栏品牌区域和 Conversation Hero。
- [x] `EXP-03` 实现 PandaAI 欢迎首页和常用金融任务入口。
- [x] `EXP-04` 在设置中增加 PandaAI Data View、Research、Experience 快捷入口与研究任务入口。
- [x] `EXP-05` 统一空状态、加载状态、权限状态和错误状态的品牌体验。
- [x] `EXP-06` 与官方 Brand Occupant 和 Theme 共存，使用明确优先级或 Bundle Patch，避免同优先级冲突。
- [x] `EXP-07` 支持通过配置替换开发标记、品牌名、主题和首页文案。
- [x] `EXP-08` 在最终品牌素材未提供时使用明确标记的可替换开发素材，不伪造正式 PandaAI Logo。
- [x] `EXP-09` 验证启用、禁用、卸载、浅色、深色、响应式布局和键盘可访问性。
- [x] `EXP-10` 文档明确首期不能通过运行时插件修改的标题、favicon 和 PWA 内容。

完成标准：安装后 DSH 的主要运行时品牌区域表现为 PandaAI；五个插件的视觉一致；禁用或卸载后恢复原界面且没有全局样式污染；最终素材可以不改业务代码直接替换。

### 阶段 5：PandaAI Research

目标：提供后续公司研究、市场复盘和风险雷达都能复用的研究结果底座。

- [x] `RES-01` 定义研究项目、数据集、字段、来源、计算结果、模型推断和附件引用的数据模型。
- [x] `RES-02` 将 PandaAI Data 结果保存为可复用的数据集，而不是只存在于一条对话消息中。
- [x] `RES-03` 提供研究工作区列表、数据集详情和对话引用入口。
- [x] `RES-04` 提供字段选择、基础筛选、排序和多个数据集的并列查看。
- [x] `RES-05` 提供折线图、柱状图、面积图、散点图和基础金融时间序列图表。
- [x] `RES-06` 提供 CSV、XLSX 数据导出。
- [x] `RES-07` 提供带来源、参数、截止日期和警告的 Markdown、HTML 研究报告。
- [x] `RES-08` 明确区分 PandaData 原始事实、程序计算值和模型推断。
- [x] `RES-09` 对完整数据、图表配置和报告使用稳定引用，控制模型上下文大小。
- [x] `RES-10` 实现导出文件名、字符编码、时区、日期和数值精度规则。
- [x] `RES-11` 对空数据、不一致字段、超大数据、失效引用和部分数据源失败进行测试。
- [x] `RES-12` 提供无真实账号的可复现研究示例和真实 PandaData SDK/MCP 分层验收场景。

完成标准：用户可把一次或多次 PandaData 查询保存到研究工作区，生成图表，导出 CSV/XLSX，并生成包含完整来源信息的 Markdown/HTML 报告；报告不会混淆事实、计算和推断。

### 阶段 6：PandaAI Suite 与发布候选

目标：完成五个插件的一键组合安装、跨插件验收和可交付产物。

- [x] `REL-01` 实现 `@panda-ai/dsh-suite` 组合 Bundle 和默认装配顺序。
- [x] `REL-02` 验证五个功能插件分别安装、合法依赖组合和 Suite 一键安装。
- [x] `REL-03` 验证 `dsh --profile <name> --dump-config` 的层顺序、ID 唯一性和用户覆盖能力。
- [x] `REL-04` 验证固定兼容版本、降级失败提示、禁用、卸载和重装。
- [x] `REL-05` 为六个公开包生成预构建 npm tarball，并在隔离 profile 中执行 packed-install 测试。
- [x] `REL-06` 运行全部静态检查、单元测试、集成测试、真实 Web UI 和打包安装测试。
- [x] `REL-07` 生成依赖许可证清单、CycloneDX SBOM 以及安全说明。
- [x] `REL-08` 完成 README、安装、配置、兼容矩阵、故障排查和用户验收文档。
- [x] `REL-09` 准备 `0.1.0` Release Candidate 和完整变更记录。
- [ ] `REL-10` 在用户授权后才创建远程仓库、推送、发布 npm 或对外部署。

完成标准：在一台干净环境中仅安装 PandaAI Suite，即可加载全部五个插件、完成模拟端到端场景并通过打包安装测试；有 PandaData 授权时额外通过真实账号验收。

## 7. 插件验收场景

### 7.1 WorkBuddy 同等水平的基础场景

1. 用户安装 PandaAI Suite。
2. 用户打开 PandaAI Data 设置页并点击“连接 PandaData”。
3. 浏览器打开 PandaData OAuth 页面，用户自行登录和授权。
4. 返回 DSH 后显示已连接，任何页面和日志中均不显示 token。
5. 用户询问“查找可以获取 A 股日线行情的数据接口”。
6. Agent 调用 `search_methods` 并展示候选接口。
7. Agent 调用 `get_method_doc` 获取准确参数。
8. Agent 调用 `call_pandadata` 获取数据。
9. Data View 显示金融表格、来源、参数、查询时间和行数。
10. 用户下载 CSV，并把结果保存到 Research 工作区。

### 7.2 差异化研究场景

1. 用户连续查询两个或多个数据集。
2. 用户把结果加入同一研究项目。
3. Research 使用所选字段生成对比图。
4. 用户导出 XLSX 数据和 HTML/Markdown 报告。
5. 报告逐项标记原始事实、程序计算和模型推断，并附数据截止日期。

### 7.3 生命周期与失败场景

- 首次授权被用户拒绝。
- OAuth state 或回调无效。
- token 过期后自动刷新。
- refresh token 失效后要求重新授权。
- PandaData 套餐没有某个接口权限。
- MCP 无响应、断线或返回协议错误。
- PandaData 返回空结果、超大结果或字段发生变化。
- DSH 重启后恢复账号状态和研究引用。
- 插件禁用或卸载后所有 effect、Remote、UI Slot 和连接都被清理。

## 8. 测试与质量门槛

| 层级 | 主要内容 | 是否需要真实账号 |
| --- | --- | --- |
| 静态检查 | TypeScript strict、lint、格式、依赖和 package 检查 | 否 |
| 单元测试 | OAuth 状态机、错误映射、结果解析、数据模型、导出 | 否 |
| Host 集成测试 | 模拟 OAuth、模拟 MCP、Credentials、Spill、Remote | 否 |
| Client 测试 | 设置页、工具卡片、表格、主题、研究工作区 | 否 |
| 装配测试 | Bundle Patch、Client Module、生命周期和清理 | 否 |
| Web e2e | 安装后页面、模拟授权、查询、保存和导出 | 否 |
| Packed install | 从 tarball 安装到干净 profile 并启动 | 否 |
| PandaData live e2e | 真实 OAuth、真实方法搜索和真实数据调用 | 是，由用户在浏览器登录 |

每个阶段合并前至少满足：

- 新增行为有对应测试。
- 构建、类型检查和相关测试全部通过。
- 对用户可见的行为有文档。
- 不提交 token、密码、`.env`、账号信息或真实返回的敏感数据。
- 打包产物不依赖 monorepo 源码路径。
- 运行时注册都能在禁用或卸载时清理。

## 9. 兼容与发布策略

1. 首期所有公开包同步使用 `0.1.0` 版本，减少跨包版本矩阵。
2. PandaAI Suite 使用精确的内部包版本，不使用 `*` 或未经验证的宽范围。
3. DeepSeek Harness peer dependency 只声明已经测试的 RC 范围；每次上游升级先在兼容分支跑完整装配测试。
4. `docs/compatibility/` 记录 PandaAI 版本、DSH 版本、DSH 提交基线、Node 版本和 PandaData MCP 验证日期。
5. npm 包发布时携带预构建 `lib/`，普通用户不需要授权依赖包在安装时执行 `prepare`。
6. Git 源码安装可以保留 `prepare`，但文档必须说明 pnpm 的 build allowlist 和供应链风险。
7. 正式 npm 发布、GitHub 推送和外部部署是单独的外部状态变更，执行前需要用户明确授权。

## 10. 安全、隐私和金融数据规则

- 用户通过 PandaData 官方 OAuth 页面登录，不向开发者或聊天发送密码、token 或 Cookie。
- token 只存在于 Host 侧受控凭证存储中；Client 仅接收枚举状态和必要的非敏感账号信息。
- OAuth state、PKCE verifier 和 callback 必须有生命周期、校验和清理。
- 日志、错误、Telemetry、测试快照和导出文件均执行凭证泄漏检查。
- 工具结果展示来源和时间，不把缓存结果描述为实时结果。
- 导出和报告保留 PandaData 的许可、套餐和数据使用边界提示。
- 首期研究功能用于数据研究和信息组织，不进行自动下单，不承诺收益，不生成伪造的实时行情。

## 11. 外部输入与阻塞处理

### 11.1 不阻塞主体开发的输入

以下内容缺失时使用可替换配置或模拟服务继续开发：

- PandaAI 最终 Logo、品牌色和正式文案。
- 最终 npm scope 和远程仓库地址。
- PandaData 真实账号授权。
- 正式开源许可证和发布渠道。

### 11.2 真实账号缺失时的处理

1. 使用本地模拟 OAuth 和 MCP 完成全部自动化测试。
2. 完成真实 PandaData live e2e 脚本，脚本不得要求用户粘贴密码或 token。
3. 继续完成 Data View、Experience、Research、Suite 和打包测试，不等待账号。
4. 当其他工作全部完成后，把状态明确写成“实现完成，真实 PandaData 验收待执行”，列出唯一剩余步骤。
5. 用户有空时只需在浏览器完成 OAuth 登录，我们再执行最终验证。

### 11.3 可以暂停并请求用户的真正阻塞项

- 需要用户在 PandaData 官方页面亲自完成登录或授权。
- 需要确认正式 Logo、商标、许可证、npm scope 所有权或发布账号。
- 需要执行尚未授权的 npm 发布、远程仓库创建、推送或生产部署。
- DeepSeek Harness 缺少必要公共扩展点，且任何外部插件兼容层都无法实现目标，需要决定是否向上游提案或维护 PandaAI Web 分发版。
- 外部协议实际行为与公开文档矛盾，模拟测试无法确定唯一安全实现，并且必须由 PandaData 团队确认。

普通代码错误、依赖冲突、类型错误、测试失败、构建问题、文档工作和可自行研究的接口问题不属于上述阻塞项。

## 12. 整体完成定义

只有满足以下条件，五插件目标才算工程完成：

- [x] PandaAI Connect、Data、Data View、Experience 和 Research 全部实现各自完成标准。
- [x] 五个插件都可以独立安装，用户可见名称都带有 PandaAI。
- [x] PandaAI Suite 可以一次安装和正确装配五个插件。
- [x] 未修改 DeepSeek Harness 主仓库。
- [x] 自动化质量门槛全部通过。
- [x] 打包产物在隔离 profile 中安装、启动、运行、卸载和重装成功。
- [x] 没有已知的凭证泄漏或未解决的安全审计问题。
- [x] 中英文用户文档、兼容矩阵和验收脚本完整。
- [ ] 官方 MCP OAuth 浏览器授权与真实 `search_methods → get_method_doc → call_pandadata` 链路由用户在 PandaData 页面完成；SDK 账号与最小行情查询已通过。
- [x] 所有不依赖官方 OAuth 的工作已完成，并且该真实验收被准确标为外部待办，没有伪报为已通过。
- [x] 形成 `0.1.0` Release Candidate；正式外部发布仍以用户授权为准。

## 13. 目标执行约定

本计划经用户批准后，再创建一个持续目标，建议目标描述为：

> 完成 PandaAI for DeepSeek Harness 首期独立 monorepo，实现 PandaAI Connect、PandaAI Data、PandaAI Data View、PandaAI Experience、PandaAI Research 和 PandaAI Suite，达到本计划定义的测试、文档、安装及验收标准；除必须由用户或外部团队处理的阻塞外持续推进，直到形成 0.1.0 Release Candidate。

执行过程中：

1. 使用本文件的任务编号持续更新进度和证据。
2. 阶段内部允许根据实测结果调整实现顺序，但不静默删除验收范围。
3. 新发现会改变产品边界、引入上游修改或产生外部状态变更时，先记录决策并请求用户批准。
4. 一般实现细节由开发过程自行决定，不要求用户逐项确认。
5. 如果某条路径被外部条件阻塞，先推进所有独立任务，再集中报告最小剩余阻塞。
6. 只有整体完成定义满足，或达到真正的外部阻塞状态，才停止该持续目标。

## 14. 审阅结论

用户已确认五插件加 Suite、运行时品牌、`@panda-ai` 暂定 scope、同步 `0.1.0` 版本和持续执行方式；正式发布仍需再次授权。下列条目保留为发布决策记录：

1. 首期范围是否就是五个功能插件加一个 Suite 组合包。
2. 是否同意先实现运行时品牌，不在首期重建浏览器标题、favicon 和 PWA Shell。
3. 是否同意 `@panda-ai` 作为暂定 npm scope，正式发布前再核对所有权。
4. 是否同意首期所有公开包同步使用 `0.1.0`。
5. 是否同意缺少真实账号时用模拟服务完成开发，把真实 OAuth 验收留为唯一外部待办。
6. 是否同意正式创建远程仓库、推送、npm 发布和外部部署需要再次明确授权。
