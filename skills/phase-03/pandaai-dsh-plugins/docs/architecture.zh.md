# 架构说明

## 1. 边界

本仓库是独立 monorepo，不修改或复制 DeepSeek Harness 主仓库。每个公开包包含：

- `cordis.patch.yml`：Profile Bundle 装配层。
- `lib/index.js`：Node Host ESM。
- 可选 `lib/client.js`：由 DSH 浏览器模块表加载的 lazy-CJS。
- `lib/types/`：发布类型声明。

当前兼容层集中在 `build/dsh-package.ts`：它统一 Host/Client 构建、DSH 外部依赖、浏览器模块包装和 CSS 内联。Suite 还使用同一处生成可由组合包内部导入的 `client-source` ESM，避免在 Web 启动后依赖动态追加客户端模块。上游客户端模块格式改变时，只需优先修改这一处。

## 2.1 Suite 激活门

Suite 的 Bundle patch 只让 `@panda-ai/dsh-suite` 控制器常驻，并把 Authorization、Connect、Data、Data View、Experience、Research 六个 Loader 行置为 `disabled: true`。因此未点击入口时，Host 不会注册 PandaData OAuth、MCP tools、Research RPC、PandaAI UI 或 Experience 主题；原生 DSH Web 继续使用自己的品牌与页面。

控制器只注册一个 loopback RPC 和一个 `sidebar.footer.action` additive 入口。点击入口后，控制器按依赖顺序解除六个 Loader 行的禁用状态；Suite 客户端同时挂载四个浏览器 UI 实现，Data 保持 Host-only。再次点击入口会先卸载客户端功能 Fiber，再按反向依赖顺序禁用六个 Loader 行，入口回到可启用状态。启用和关闭过程都采用 single-flight，并在任一 Host 行失败时回滚已变更行。Loader 根树是进程内存状态，重启后 patch 会再次从未激活状态开始。

## 3. 数据链路

```text
PandaAI Connect
  PandaData OAuth 2.1 / PKCE
  → DSH Credentials（Host only）
  → authenticated Streamable HTTP transport

PandaAI Data
  MCP listTools / callTool
  → stable mcp__pandadata__* DSH tools
  → full content + provenance envelope
  → bounded presentation metadata + 1 MB host render guard
  → DSH spill policy for oversized model-facing text

PandaAI Data View
  DSH presentation metadata（最多 200 行预览）
  → financial table / errors / CSV / JSON
  → optional save-dataset RPC

PandaAI Research
  DSH storage-domain: pandaai_research
  → notebooks / source datasets / chart configs
  → Markdown / HTML / CSV / XLSX
```

Host 负责 OAuth、MCP、持久化、导出和完整数据。Client 只接收展示状态、工具结果及用户主动保存的数据；任何 RPC 都不返回 access token、refresh token 或 PKCE verifier。

## 4. PandaAI Connect

- MCP SDK `OAuthClientProvider` 持有客户端元数据、动态注册信息、tokens、discovery state 与一次性 verifier。
- 授权回调固定为 loopback `http://127.0.0.1:<port>/pandaai/oauth/callback`。
- `OAuthCallbackBroker` 实现一次性 state、重放拒绝、并发替换、取消和五分钟超时。
- DSH Authorization 负责单 key 并发控制与授权生命周期；DSH Credentials 负责原子持久化。
- Client Remote 只提供 `status`、`begin`、`disconnect`；status 是无 secret 的有限结构。

## 5. PandaAI Data

默认地址为 `https://pandadatamcp.pandaaiquant.com/mcp`。Data 复用 Connect 创建的认证 transport，不读取 token。

MCP 工具名会经过确定性规范化和 SHA-256 后缀，最大 64 字符。官方六个工具保持：

- `mcp__pandadata__auth_status`
- `mcp__pandadata__sdk_status`
- `mcp__pandadata__list_methods`
- `mcp__pandadata__search_methods`
- `mcp__pandadata__get_method_doc`
- `mcp__pandadata__call_pandadata`

工具 schema 从服务端发现并保留；不支持的 schema 安全退化为开放对象。发现阶段最多接受 64 个工具、16 页和每个 schema/description 64 KiB，避免异常服务端响应耗尽 Host。`call_pandadata` 的说明强制 Agent 先搜索、再读方法文档，避免猜测方法名和参数。

结果信封包含 provider、service、MCP tool、PandaData method、脱敏参数、查询时间、数据截止时间、warnings 与 `sha256:` 内容引用。完整文本仍进入 DSH 工具管线，由 profile 的 Spill policy 控制模型上下文；Host 对最终渲染文本设置 1 MiB 保护，Data View 元数据最多携带 200 行且总大小约束为 256 KiB。

## 6. PandaAI Data View

六个已知工具注册 keyed Tool View。未知或新增工具没有匹配 renderer 时自动回退到 DSH 通用卡片，不会阻断对话。

表格最多展示 50 列和 200 行预览，浏览器内支持稳定排序、每页 50 行、列显隐、空值/日期/数值格式化、复制、CSV 和 JSON。CSV 与复制内容会中和公式前缀，原始值不被改写；格式化只影响显示。

保存到 Research 时传递来源信封。如果卡片已截断，会写入明确 warning，不把预览误称为完整数据。

## 7. PandaAI Experience

Experience 使用低数值高优先级占用 DSH 的 sidebar mark/name 与 conversation hero mark，并以可撤销 theme override 覆盖品牌、成功态和侧边栏令牌。所有 `<style>` 带插件标记并随 fiber 移除。

默认 Logo 是明确标记的代码生成开发素材。部署方可以在客户端模块加载前设置公共的 `window.__PANDAAI_EXPERIENCE_CONFIG__`，覆盖品牌名、标记文本、浅/深主色、欢迎文案和常用任务；该对象不接受或存储 secret。

浏览器 title、favicon 与 PWA manifest 属于静态 Web Shell，不在运行时插件的安全扩展点内。

## 8. PandaAI Research

Research 使用 DSH `storage-domain` 的 `pandaai_research` KV domain。最多保存 500 个 notebook；每个 notebook 不超过 64 MiB、每本 50 个数据集、每个数据集 10,000 行/100 列/16 MiB、单行 512 KiB、100 个图表和 100,000 字备注；来源参数不超过 512 KiB，导出文件不超过 32 MiB。

数据集的 `kind` 必须是：

- `source`：PandaData 或其他明确来源的原始事实。
- `calculation`：程序计算值。
- `inference`：模型推断。

研究备注固定标记为“模型推断/人工判断”。Markdown/HTML/XLSX 都保留来源，Markdown 会转义报告字段，CSV 防止以 `= + - @` 开头的单元格触发公式注入。图表配置引用稳定 dataset ID；删除数据集会同时删除其图表。

## 9. 生命周期

所有 Host service、Authorization flow、HTTP route、RPC、工具、UI Slot、主题层和 style tag 都通过 Cordis fiber/effect 注册。禁用或卸载会调用 disposer，关闭 MCP client 和 storage domain，并撤销 UI 注册。用户数据不因包卸载自动删除。
