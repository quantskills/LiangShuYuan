# 安装与卸载

## 1. 兼容要求

- Node.js：`^22.19.0 || >=24.0.0`
- pnpm：`11.19.x`
- DeepSeek Harness：`0.1.1-rc.2`
- 浏览器端：DSH Web profile，且只能从 loopback 或 DSH 明确信任的 Host 访问

当前 `@panda-ai` 包尚未发布到 npm。以下分别说明未来正式安装和当前本地 RC 安装。

## 2. 正式发布后的推荐安装

```bash
dsh plugin --profile web add @panda-ai/dsh-suite
dsh --profile web --dump-config
dsh --profile web
```

`--dump-config` 中应按顺序出现：

1. `pandaai-authorization`
2. `pandaai-connect`
3. `pandaai-data`
4. `pandaai-data-view`
5. `pandaai-experience`
6. `pandaai-research`

`pandaai-authorization` 是 PandaAI Connect 所需的 DSH 公共授权服务，不是第六个 PandaAI 功能插件。

Suite 安装后默认只加载控制入口，六个 PandaAI 功能/依赖行均处于禁用状态；原生 DSH 的品牌、首页、设置壳和工具不被替换。打开 Web 后，在左侧栏点击 **启用 PandaAI**，Suite 才会一次性启用 Connect、Data、Data View、Experience、Research 及其授权依赖。入口启用后会显示 **关闭 PandaAI**，再次点击即可卸载 PandaAI UI、主题和 Host 能力，恢复原生状态；服务重启后也会重新回到未点击入口的原生状态。

不要同时添加 `@panda-ai/dsh-suite` 与五个单插件 Bundle。Suite 已经装配五个插件；重复激活会触发 Cordis ID 或服务冲突。

## 3. 当前源码 RC

在仓库根目录执行：

```bash
pnpm install --frozen-lockfile
pnpm check
pnpm release:report
pnpm release:pack
```

输出：

```text
dist/packs/panda-ai-dsh-connect-0.1.0.tgz
dist/packs/panda-ai-dsh-data-0.1.0.tgz
dist/packs/panda-ai-dsh-data-view-0.1.0.tgz
dist/packs/panda-ai-dsh-experience-0.1.0.tgz
dist/packs/panda-ai-dsh-research-0.1.0.tgz
dist/packs/panda-ai-dsh-suite-0.1.0.tgz
```

由于内部包尚未发布，本地 profile 的包管理器必须能从上述五个 tarball 解析 Suite 的精确 `0.1.0` 依赖。测试使用的安全做法是在隔离 profile 的 `pnpm-workspace.yaml` 中把五个 `@panda-ai/*` 包映射到绝对 tarball 路径，再把 Suite 作为唯一 PandaAI Bundle。

Profile 的 `package.json`：

```json
{
  "dependencies": {
    "@panda-ai/dsh-suite": "file:/ABSOLUTE/PATH/dist/packs/panda-ai-dsh-suite-0.1.0.tgz"
  },
  "dsh": {
    "profile": {
      "bundles": [
        "@deepseek-ai/dsh-base",
        "@deepseek-ai/dsh-web-app",
        "@panda-ai/dsh-suite"
      ]
    }
  }
}
```

同目录的 `pnpm-workspace.yaml`（pnpm 11 不再从 `package.json#pnpm.overrides` 读取 overrides）：

```yaml
packages:
  - .

nodeLinker: hoisted
autoInstallPeers: false

overrides:
  '@panda-ai/dsh-connect': file:/ABSOLUTE/PATH/dist/packs/panda-ai-dsh-connect-0.1.0.tgz
  '@panda-ai/dsh-data': file:/ABSOLUTE/PATH/dist/packs/panda-ai-dsh-data-0.1.0.tgz
  '@panda-ai/dsh-data-view': file:/ABSOLUTE/PATH/dist/packs/panda-ai-dsh-data-view-0.1.0.tgz
  '@panda-ai/dsh-experience': file:/ABSOLUTE/PATH/dist/packs/panda-ai-dsh-experience-0.1.0.tgz
  '@panda-ai/dsh-research': file:/ABSOLUTE/PATH/dist/packs/panda-ai-dsh-research-0.1.0.tgz
```

这只是未发布 RC 的本地解析方式。正式 npm 发布后，Suite 的精确依赖会由包管理器自动安装，不需要 overrides。

## 4. 单插件安装

- Connect：`dsh plugin --profile web add @panda-ai/dsh-connect`
- Data：`dsh plugin --profile web add @panda-ai/dsh-data`，Bundle 自动加入 Connect 和 Authorization
- Data View：`dsh plugin --profile web add @panda-ai/dsh-data-view`，Bundle 自动加入 Data、Connect 和 Authorization
- Experience：`dsh plugin --profile web add @panda-ai/dsh-experience`
- Research：`dsh plugin --profile web add @panda-ai/dsh-research`

Data View 的“保存到 Research”是可选协作面；Research 未安装时，数据表格、下载与查询本身仍可用。

## 5. PandaData 授权

1. 启动 DSH Web。
2. 打开设置 → PandaAI Connect。
3. 点击“连接 PandaData”。
4. 只在 PandaData 官方页面登录并同意授权。
5. 回到 DSH，点击“刷新状态”。
6. 打开 PandaAI Data View，确认状态为 Ready 且发现六个工具。

不要把账号密码写入 DSH 配置。`local/pandadata-credentials.local.json` 只用于开发期 SDK live smoke，不是正式插件配置。

## 6. 升级、禁用与卸载

发布后升级：

```bash
dsh plugin --profile web add @panda-ai/dsh-suite@0.1.0
```

卸载：

```bash
dsh plugin --profile web remove @panda-ai/dsh-suite
```

卸载 Bundle 会在下次 profile 启动时撤销 Host service、RPC、工具、UI Slot、主题覆盖和样式。PandaAI Research 的持久化数据与 PandaAI Connect 凭据属于用户本地数据，包卸载不主动删除；需要清理时先在 UI 删除研究工作区并点击 Connect 的“断开连接”。

降级到未知 DSH 版本会因精确 peer dependency 或扩展点差异明确失败；不要用 `--force` 绕过兼容检查。

## 7. pnpm build allowlist

本仓库只允许 `esbuild` 的安装期构建脚本：

```yaml
allowBuilds:
  esbuild: true
```

预构建 tarball 已包含 `lib/`，普通用户无需执行 PandaAI 源码的 `prepare`。从任意 Git 源安装都会扩大供应链执行面，生产环境应优先使用经校验的 npm 版本或本仓库生成的 tarball 与哈希。
