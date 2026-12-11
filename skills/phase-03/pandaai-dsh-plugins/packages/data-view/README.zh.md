# PandaAI Data View

为 PandaAI Data 的六个 MCP 工具提供专用结果卡片：金融表格、错误分类、来源/方法/参数/时间、200 行安全预览、排序、分页、列显隐、复制、CSV/JSON，以及保存到 PandaAI Research。未知工具安全回退到 DSH 通用卡片。

本 Bundle 自动装配 PandaAI Data、Connect 与 Authorization。Research 是可选协作插件。

复制操作会优先使用 Clipboard API，失败时回退到浏览器兼容的 textarea 复制，并显示成功或失败反馈。JSON/CSV 下载会先将隐藏链接挂载到 DOM，再延迟释放 Blob URL，避免受控浏览器中点击后没有文件或反馈。
