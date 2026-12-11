# 0.1.0 RC 验收报告

日期：2026-08-24（Asia/Shanghai）

## 1. 交付物

| 交付物 | 结果 | 证据 |
| --- | --- | --- |
| 独立 monorepo | 通过 | 独立 Git 仓库、pnpm workspace、未修改上游 |
| PandaAI Connect | 通过（真实 OAuth 见外部步骤） | Host/Client 构建；OAuth provider 与 callback 状态测试 |
| PandaAI Data | 通过（真实 OAuth 见外部步骤） | in-memory MCP 分页发现、调用、错误、取消、断线、schema change 测试 |
| PandaAI Data View | 通过 | 结果模型/错误/排序/格式化测试与隔离 DSH Web 页面验证 |
| PandaAI Experience | 通过 | 品牌/config 测试与隔离 DSH Web sidebar/hero/settings 验证 |
| PandaAI Research | 通过 | 持久化 service、边界、图表 model、四类导出；XLSX 解包与公式注入测试 |
| PandaAI Suite | 通过 | opt-in 入口、禁用态原生 Web、点击后五插件联动、packed profile boot、卸载与重装 |
| 六个 tarball | 通过 | `dist/packs/*.tgz`，pack 后无 monorepo 路径依赖 |

## 2. 自动化验收

本地 RC 最终回归命令：

```bash
pnpm lint
pnpm build
pnpm typecheck
pnpm test
pnpm test:coverage
pnpm release:report
pnpm audit:prod
pnpm release:pack
```

模拟覆盖包括：

- OAuth client/discovery/token 保存、token invalidation、state 错误、拒绝、取消、过期、回放和并发替换。
- MCP 分页工具发现、六工具注册、方法调用、服务错误、权限错误、取消、断线、重复工具和服务端 schema/list change。
- Data View JSON/text 解析、200 行/50 列边界、CSV quoting/formula injection、错误分类、稳定排序、日期/数值格式化。
- Research 空数据、不一致字段、超大数据/字节边界、失效数据集/图表引用、稳定过滤/排序、OHLC、CSV formula injection、HTML/Markdown escaping、XLSX 文件生成与浏览器下载。
- Suite 插件顺序、版本、激活门、品牌命名与凭据 ignore 规则。

最终回归为 14 个测试文件、46 项测试全部通过。覆盖率为 Statements 68.41%、Branches 58.46%、Functions 64.23%、Lines 75.25%，超过仓库门槛。

## 3. Packed DSH 集成验收

使用独立 `DSH_HOME` 与隔离 Web profile，让 `package.json` 只直接依赖 PandaAI Suite；五个内部包由 Suite 的精确 `0.1.0` 依赖和本地 RC overrides 解析。

已验证：

- Host 启动成功；Suite 控制器常驻，Authorization、Connect、Data、Data View、Experience、Research 六个 Loader 行默认 `disabled: true`。
- 未点击入口时，原生 DSH 品牌、首页、设置壳和工具保持不变；页面只多一个左侧栏 PandaAI 入口。
- 点击入口后，Suite 按依赖顺序启用 Authorization、Connect、Data、Data View、Experience、Research；四个浏览器 UI 实现随入口激活，Data 保持 Host-only。
- 点击已启用入口后，四个浏览器 UI 实现卸载，六个 Loader 行按反向依赖顺序关闭，页面恢复原生 DSH。
- `--dump-config` 顺序正确、ID 唯一。
- Suite 客户端包含 Connect、Data View、Experience、Research 的可组合 ESM 实现；其自身的 lazy-CJS 入口未激活前只注册控制按钮。
- Connect RPC 返回未连接安全状态，未包含 token。
- Data RPC 在未授权时安全返回 disconnected/0 tools。
- Research RPC 能保存两行数据、添加图表、导出并解包含来源工作表的有效 XLSX，然后清理测试工作区。
- 点击入口后浏览器 console 无错误；侧边栏与 hero 显示 PandaAI；设置导航显示 PandaAI Connect、PandaAI Data View、PandaAI Experience、PandaAI Research。
- Experience 快捷任务能写入剪贴板并显示成功状态。
- `dsh plugin remove` 后所有 PandaAI 配置项消失；从 RC tarball 重装后六个配置项按原顺序恢复。
- 关闭 profile 后 Host 进程退出；注册随 fiber 清理。

## 4. PandaData live 结果

使用被忽略且权限为 `0600` 的本地开发凭据文件与 `panda_data 0.0.14` 执行 SDK smoke：

```json
{
  "sdkVersion": "0.0.14",
  "authentication": "ok",
  "query": "ok",
  "symbol": "000001.SZ",
  "dateRange": ["20250102", "20250103"],
  "rows": 2,
  "columns": ["symbol", "date", "open", "high", "low", "close", "volume"]
}
```

该结果证明账号权限与 PandaData 数据查询可用，但不等同于官方 MCP OAuth。正式产品链路的唯一外部待办是：用户在 PandaAI Connect 打开的 PandaData 官方页面亲自完成 OAuth，然后执行 `search_methods → get_method_doc → call_pandadata`。密码脚本不能代替这一步。

## 5. 安全验收

- 本地凭据与 SDK 状态文件被 Git ignore；未进入包文件列表。
- token 不跨 RPC；错误信息具有 OAuth 与 bearer 形状脱敏。
- HTML/Markdown/CSV/XLSX 导出注入防护、Data View CSV/复制公式防护和浏览器下载行为有自动化测试；XLSX 只写入 inline string 或数值单元格，不生成公式。
- 根工作区与 Suite-only 消费者 profile 的生产依赖审计均为 `No known vulnerabilities found`。
- 许可证清单与 322 组件 CycloneDX SBOM 已在最终回归生成。
- 未进行 npm 发布、远程仓库创建、推送或外部部署。

## 6. RC 边界

该交付是可本地安装与继续联调的 `0.1.0` Release Candidate，不是已公开发布的正式版本。以下事项需要项目所有者或外部系统参与，不阻塞本地 RC 形成：

1. 用户完成官方 MCP OAuth 浏览器授权。
2. PandaAI 提供最终 Logo、品牌规范和正式文案。
3. 确认许可证与 `@panda-ai` npm scope 所有权。
4. 明确授权创建远程仓库、推送、npm 发布与部署。
