# PandaAI Suite

PandaAI for DeepSeek Harness 的推荐组合安装包。安装后默认保持原生 DSH Web，只在左侧栏增加一个 PandaAI 入口；点击入口后才会一起启用：

- PandaAI Connect
- PandaAI Data
- PandaAI Data View
- PandaAI Experience
- PandaAI Research

Suite 按依赖顺序装配五个插件。未点击入口时，五个功能插件及其 UI、工具、主题和路由均不生效；再次点击已启用的入口即可关闭 PandaAI 层并恢复原生 DSH。不要在同一个 DSH profile 中同时重复添加 Suite 与单插件 Bundle。

```bash
dsh plugin --profile web add @panda-ai/dsh-suite
```

本地未发布 RC 还需要通过 tarball overrides 提供五个精确依赖，详见仓库根目录 `docs/install.zh.md`。
