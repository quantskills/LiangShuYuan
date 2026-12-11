# 故障排查

## Connect 显示“未连接”

- 确认浏览器授权页来自 PandaData 官方域名。
- 授权后返回 DSH 并点击“刷新状态”。
- 如果页面长时间显示“等待授权”，点击“取消授权”终止当前流程，再点击“连接 PandaData”重新打开官方授权页。
- 如果显示“需要重新授权”，先断开，再重新连接。
- 不要手工复制 callback URL 的 `code`、`state` 或 token 到日志/聊天。

## Data View 显示 0 个工具

- 先确认 Connect 状态为“已连接”。
- 点击 PandaAI Data View 的“重新连接”。
- 官方服务正常时应发现六个 `mcp__pandadata__*` 工具。
- 如果 MCP 返回 schema 变化，插件会保留可支持的 schema；不支持的部分退化为开放参数对象，并在测试/日志中报告。

## 无权限或套餐错误

Data View 会区分授权失效与套餐权限。套餐错误不会通过重新登录自动解决；应检查 PandaData 账号权限，或用 `search_methods` 查找当前套餐可用的替代方法。

## 日期或证券代码错误

先调用 `get_method_doc`。常见日期是 `YYYYMMDD`；常见 A 股代码为 `000001.SZ` 或 `600000.SH`。插件只给提示，不会在含义不明确时擅自补后缀或换日期。

如果 `call_pandadata` 的服务端 schema 明确要求 `parameters`、`params` 或同类嵌套对象，插件会按该 schema 把外层未知方法参数归入嵌套对象；其他字段仍按服务端 schema 原样发送。临时网络错误会自动进行有限次数重试，持续失败时再显示网络错误。

## Data View 复制或下载没有结果

- 确认浏览器允许当前 DSH 页面访问剪贴板；不允许时插件会尝试 textarea 回退，并在卡片下方显示失败原因。
- 下载按钮会在页面中创建临时隐藏链接并在一秒后释放对象 URL。若仍无文件，请检查浏览器下载拦截提示或当前 profile 的下载权限。
- 下载内容对应卡片当前可见的预览行；大结果的完整内容仍以来源引用和 DSH Spill 为准。

## 大结果被截断

Data View 为保护浏览器只展示前 200 行，模型文本还可能被 DSH Spill policy 替换为头尾预览与完整结果 locator。下载卡片 CSV/JSON 得到的是卡片当前可见数据；保存到 Research 时若已截断会附 warning。需要完整研究数据时应缩小查询范围分批保存，或通过 DSH 的 Spill 引用恢复完整结果。

## Research 图表为空

- Y 字段必须包含可转换为有限数值的值。
- candlestick 需要 `open`、`high`、`low`、`close`；缺失时会安全退化为点。
- 删除数据集会同时删除引用它的图表；失效引用在加载或测试中明确报错。

## 本地 Suite tarball 安装找不到 `@panda-ai/*`

这些包尚未发布。按 [安装说明](install.zh.md) 在隔离 profile 的 `pnpm-workspace.yaml#overrides` 中映射五个依赖 tarball。不要使用 `--force` 安装半套依赖。

## DSH 升级后插件无法加载

`0.1.0` 只验证 DSH `0.1.1-rc.2`。先恢复到该版本，再在兼容分支升级 peer dependency 并运行完整 packed-install/Web 验收。不要直接扩大 peer range。
