# 题2 · EVO 盈亏归因 Skill

量枢院 TS202610208D7213，v0.9.3。阅读 `evo-pnl-attribution/SKILL.md` 和 `题2成果报告_v0.9.3.md`。推荐 Python 3.11。已归档证据的核验仅使用压缩包及标准库，程序会在临时目录复核：

```sh
python3 -B verify_evidence.py
```

核验应得到开发差额 -360 元、一次独立审查退修，保留集差额 -4,924 元、883 合约日及 12 份日账零残差。回执为 `more_evidence`。

| 内容 | 用途 |
| --- | --- |
| `evo-pnl-attribution/scripts/` | 源码参数核对、双边机制审查、成交反馈与单文件构建 |
| `evo-pnl-attribution/deployment/` | EVO 实际使用的开发入口、例示计划、冻结回放依赖、正式执行脚本与输入 |
| `evidence/开发_冻结原版A2511.zip` | 从原生冻结队列提取原回执及 A2511.DCE 单格的源码、数据与原版回放 |
| `evidence/开发_EVO原件.zip` | 实际计划、候选、作者/审查、退修、成交与日账 |
| `evidence/保留集_EVO原件.zip` | 旧行情盘点、独立审查、正式查询、六格两臂及原始账目 |
| `evidence/本地五轮与错误回归.json` 与 `历史错误原稿.json` | 历史稿错误与本地五轮反馈的验证记录 |
| `evidence/保留集_执行回执.json` | 作者项目实际 EVO 入口的完成回执与原件 ZIP 哈希 |

复跑开发实验时，将开发原版 ZIP 内的 `results/` 恢复至项目的 `reports/task2_full_history_cohort_20261117T145823249642Z/`。在项目根放置 r5 单文件入口、v0.9.0r3 运行包和 v0.9.3 计划，设置新的执行 ID。按照包内 Skill 的运行说明分会话使用。不改开发原件。

案例以原题2 EVO 项目演示，正式原件已锁定用于只读复核。缺审查、输入变更、账目异常、回放部分失败及修正耗尽时，退出并保留回执。
