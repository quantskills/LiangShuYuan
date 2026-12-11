# PandaAI Data

把 PandaData 官方远程 MCP 映射成 DeepSeek Harness 工具：认证状态、SDK 状态、方法列表、方法搜索、方法文档和数据调用。模型工具名保持 `mcp__pandadata__*` 稳定命名，保留服务端 schema，并附加来源、工具、方法、脱敏参数、查询时间、截止时间、warning 和内容哈希。

本 Bundle 会自动装配 PandaAI Connect 与 DSH Authorization。Agent 必须按 `search_methods → get_method_doc → call_pandadata` 使用，不能猜测方法名或参数。大文本结果兼容 DSH Spill policy。

对 `search_methods` 等只读调用，遇到 `fetch failed`、超时或临时网络错误时会进行有限次数的退避重试。`call_pandadata` 始终以服务端 schema 为准；当 schema 明确要求 `parameters`/`params` 等嵌套对象时，外层传入的未知方法参数会自动归入对应对象，并在来源参数中记录实际发送的结构。

Host 诊断会脱敏 token 形状的错误内容。MCP 发现最多接受 64 个工具、16 页以及每个 schema/description 64 KiB；展示元数据限制约 256 KiB，过大的渲染文本也会在进入 DSH 管线前截断保护。
