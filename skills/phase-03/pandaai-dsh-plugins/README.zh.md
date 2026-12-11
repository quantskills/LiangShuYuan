# PandaAI for DeepSeek Harness

PandaAI 官方金融数据与研究体验的独立第三方 DeepSeek Harness 插件 monorepo。它不修改 DeepSeek Harness 主仓库，五个功能插件可单独安装，`PandaAI Suite` 提供推荐的一键组合装配。

当前版本：`0.1.0` Release Candidate。npm 尚未发布；源码仓库目前以私有 GitHub 仓库形式维护，正式发布需要项目所有者另行授权。

仓库地址：[github.com/lxj808624/pandaai-dsh-plugins](https://github.com/lxj808624/pandaai-dsh-plugins)

[English](README.md)

## 前置要求：先安装 DeepSeek Harness

PandaAI 插件运行在 DeepSeek Harness 中，因此请先安装并启动 Harness，再安装本仓库的 PandaAI 插件：

- [DeepSeek Harness 官方快速开始](https://www.deepseek.com/harness/) —— 使用 `npx @deepseek-ai/dsh web` 启动 Web UI。
- [DeepSeek Harness 官方源码仓库](https://github.com/deepseek-ai/deepseek-harness) —— 查看源码、版本和安装说明。
- [Harness 插件官方文档](https://deepseek-harness.github.io/deepseek-harness/develop/basic/) —— 了解插件形态、配置、开发、打包与安装。

## 首期插件

| 用户看到的名称 | npm 包 | 主要能力 |
| --- | --- | --- |
| PandaAI Connect | `@panda-ai/dsh-connect` | PandaData OAuth 2.1/PKCE、Host 凭据存储、刷新/断开、脱敏状态页 |
| PandaAI Data | `@panda-ai/dsh-data` | 官方 PandaData MCP 六个元工具、严格搜索→文档→调用工作流、来源信封、大结果 Spill 兼容 |
| PandaAI Data View | `@panda-ai/dsh-data-view` | 金融表格、PandaAI 结果徽标、排序、分页、列显隐、错误说明、CSV/JSON、保存到 Research |
| PandaAI Experience | `@panda-ai/dsh-experience` | 提供的 PandaAI Logo 与宇航员背景、运行时品牌、浅/深色令牌、常用金融任务入口 |
| PandaAI Research | `@panda-ai/dsh-research` | 持久化工作区、筛选/排序、五类图表、来源区分、CSV/XLSX/Markdown/HTML |
| PandaAI Suite | `@panda-ai/dsh-suite` | 增加一个左侧栏入口；点击后按依赖顺序启用以上五个插件 |

PandaAI Data 与 PandaAI Data View 的 Bundle 会自动装配其所需的 Connect/Authorization；Research 与 Experience 可以完全独立使用。Suite 安装后默认不启用五个功能插件，不会改写原生 DSH Web；只有点击左侧栏的 PandaAI 入口后，五个插件才会一起启用。再次点击已启用的入口即可关闭 PandaAI 层并恢复原生 DSH；重启服务也会回到未启用状态。同一 profile 中不要同时激活 Suite 和五个单插件 Bundle，否则会产生重复 ID。

## 快速开始（源码 RC）

要求 Node `^22.19.0 || >=24.0.0`、pnpm `11.19.x`，以及 DeepSeek Harness `0.1.1-rc.2`。

```bash
pnpm install --frozen-lockfile
pnpm check
pnpm release:pack
```

六个预构建 tarball 会生成到 `dist/packs/`。由于 `@panda-ai` 包尚未发布到 npm，本地 packed-install 需要把五个依赖 tarball 与 Suite tarball一同提供给 profile，但只在 `dsh.profile.bundles` 中激活 Suite；正式发布后用户只需：

```bash
dsh plugin --profile web add @panda-ai/dsh-suite
```

详细步骤见 [安装说明](docs/install.zh.md)。

## 使用方式

1. 在 DSH 设置中打开 **PandaAI Connect**，点击“连接 PandaData”。
2. 在 PandaData 官方页面完成 OAuth 授权；令牌只进入 Host 侧 DSH Credentials。
3. 向 Agent 描述所需金融数据。PandaAI Data 要求先调用 `search_methods`，再调用 `get_method_doc`，最后调用 `call_pandadata`。
4. 在 PandaAI Data View 卡片查看来源、参数、查询时间、截止日期并下载，或保存到 **PandaAI Research**。
5. 在 Research 中并列查看多个数据集，筛选/排序，生成 line、bar、area、scatter 或 candlestick 图表并导出报告。

## 常用命令

```bash
pnpm lint                 # manifest、格式、凭据忽略与发布文件检查
pnpm typecheck            # 六个包的 TypeScript strict 检查
pnpm test                 # 单元与模拟 OAuth/MCP/Research 集成测试
pnpm test:coverage        # V8 覆盖率报告
pnpm build                # 预构建 Host ESM 与浏览器 lazy-CJS
pnpm release:report       # 许可证清单与 CycloneDX SBOM
pnpm audit:prod           # 生产依赖高严重度审计
pnpm release:pack         # 生成六个 npm tarball
pnpm verify:pandadata     # 使用被忽略的本地文件执行 PandaData SDK live smoke
```

## 安全边界

- 不要把用户名、密码、token、Cookie 或 `.env` 提交到仓库或粘贴到聊天；官方产品链路使用 PandaData OAuth。
- OAuth token、PKCE verifier 与客户端注册信息只存在于 Host。Client RPC 仅返回枚举状态、服务地址和安全时间信息。
- 本仓库的账号 live 脚本只读取 `local/*.local.json`，该模式已被 `.gitignore` 排除；脚本抑制 SDK 账号日志，也不会生成 `user.json`。
- 数据结果显示来源、查询时间、参数、内容哈希与警告。Research 报告明确区分原始事实、程序计算和模型推断。
- 本项目用于金融数据研究，不自动下单，不承诺收益，输出不构成投资建议。

更多信息见 [安全说明](SECURITY.md)、[架构](docs/architecture.zh.md)、[兼容矩阵](docs/compatibility/0.1.0.md) 与 [RC 验收报告](docs/acceptance-0.1.0-rc.md)。

## 当前边界

- `0.1.0` 已将提供的 PandaAI Logo 和宇航员背景嵌入 Experience；Connect 与 Data View 的独立浏览器 Bundle 也内置 Logo。
- 运行时插件可以替换 DSH 的侧边栏/会话品牌和主题，不能安全地替换浏览器标题、favicon 与 PWA manifest；完整白标属于后续 PandaAI Web 分发版。
- PandaData SDK 真实账号查询已通过；官方 MCP OAuth 的最后一步必须由用户在浏览器亲自授权，不能用密码脚本代替。
- 当前许可证为 `UNLICENSED`。在明确许可证、npm scope 所有权和发布渠道前不得对外发布。

## 贡献者

本项目由 PandaAI 项目贡献者 `liuxiangjun` 维护。如有问题，可[提交 Issue](https://github.com/lxj808624/pandaai-dsh-plugins/issues)。

[完整实施计划](PLAN.md) · [变更记录](CHANGELOG.md)
