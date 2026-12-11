# PandaAI Research

持久化金融研究工作区，支持模型和 Web 创建工作区、保存 PandaData 数据集、筛选/排序、多数据集并列查看、line/bar/area/scatter/candlestick 图表，以及 Markdown、HTML、CSV 与 XLSX 导出。

每个数据集保留来源、方法、参数、查询时间、截止时间、warning 与结果引用，并强制区分原始事实、程序计算和模型推断。备注明确标记为推断/人工判断。

Research 具有存储和导出上限：最多 500 个工作区；每本 50 个数据集；每个数据集最多 10,000 行、100 列、16 MiB；每本工作区最多 64 MiB；单次导出最多 32 MiB。来源参数中的 token、密码、secret、Cookie 和 API Key 等字段会脱敏后保存。
