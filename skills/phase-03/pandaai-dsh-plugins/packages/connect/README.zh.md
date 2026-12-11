# PandaAI Connect

PandaAI Connect 为 DeepSeek Harness 提供 PandaData OAuth 2.1/PKCE 连接。授权流程、动态客户端信息、令牌刷新、一次性 callback state 和凭据读写全部位于 Host；Web 客户端只能读取脱敏状态并打开 PandaData 官方授权页面。

安装包：`@panda-ai/dsh-connect`

```bash
dsh plugin --profile web add @panda-ai/dsh-connect
```

连接入口位于设置 → PandaAI Connect。授权等待期间可以点击“取消授权”，取消后可重新发起一轮 OAuth。不要把 PandaData 密码或 token 写入 DSH 配置。回调固定使用 loopback WebServer，拒绝错误 state、过期回调和重放。
