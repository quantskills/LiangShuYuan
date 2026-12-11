# 配置说明

## PandaAI Connect

`0.1.0` 固定使用官方 PandaData MCP：

```text
https://pandadatamcp.pandaaiquant.com/mcp
```

OAuth 回调固定使用当前 DSH WebServer 的 loopback 端口。连接、刷新与断开均在设置 → PandaAI Connect 操作。该版本不支持把自定义 token 或密码写入配置。

## PandaAI Data

Data 的 MCP 超时为 60 秒。工具列表通过服务端分页发现，并在 `notifications/tools/list_changed` 后原子替换。参数必须以 PandaData 方法文档为准：常见日期格式为 `YYYYMMDD`，证券代码通常需要 `.SZ`、`.SH` 等市场后缀，但插件不会自动改写有歧义的值。

## PandaAI Experience

在客户端模块加载前可以设置一个公开的展示对象：

```html
<script>
window.__PANDAAI_EXPERIENCE_CONFIG__ = {
  brandName: 'PandaAI',
  markText: 'P',
  primaryLight: '#087f5b',
  primaryDark: '#63e6be',
  welcome: '用 PandaData 开始一项可追溯的金融研究',
  quickTasks: ['查找 A 股日线方法，并先阅读文档。']
}
</script>
```

这是公开展示配置，不能放 token、账号或任何 secret。最终 Logo 应作为经过品牌方确认的代码/静态资产替换当前开发 mark。

## PandaAI Research

Research 数据随 DSH profile 的 storage backend 保存。没有独立云同步。导出的日期/时间保留来源字符串；查询时间统一为 ISO 8601 UTC。CSV 使用 UTF-8 BOM 和 CRLF，XLSX 包含 `PandaAI Sources` 来源工作表。
