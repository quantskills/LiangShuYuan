# PandaData 真实账号联调

PandaAI 正式插件通过 PandaData 官方 OAuth 页面完成登录。请不要把 PandaData 用户名、密码、Cookie、access token 或 refresh token 写入 DSH 配置、源码、日志或聊天。

仅开发期 SDK smoke 可以读取 `local/pandadata-credentials.local.json`。该敏感文件必须保持 `0600`，匹配 `.gitignore` 的 `local/*.local.json`，且不得加入 Git；格式参考 `local/pandadata-credentials.example.json`。脚本会禁止 SDK 写出 `user.json`，抑制账号日志，并且只打印版本、查询状态、代码、日期范围、行数和列名。

执行 SDK smoke：

```bash
pnpm verify:pandadata
```

这只能证明账号和 PandaData SDK 数据权限可用，不能证明 MCP OAuth 已完成。

需要执行正式产品联调时，启动 DSH Web，在 PandaAI Connect 点击“连接 PandaData”，然后只在浏览器打开的 PandaData 官方页面中亲自登录和授权。

授权成功后，token 由 DeepSeek Harness Host 侧的 Credentials 服务保存。PandaAI Client、模型上下文、普通配置文件、日志和测试快照都不能读取原始 token。

官方 OAuth 尚未完成时，自动化测试使用模拟 OAuth 与内存 MCP 服务继续运行。测试报告会把 SDK live、模拟 MCP 和官方 MCP OAuth 三层结果分开记录，不会把模拟测试写成真实 OAuth 验收通过。
