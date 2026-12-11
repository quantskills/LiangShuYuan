# 豆油—豆粕产业链套利

[研究报告](研究报告.md) · [提交页项目说明](提交页项目说明.md) · [提交验收清单](提交验收清单.md) · [冻结规则](研究协议.md) · [样本外图表](results/local/样本外与失效案例.png)

[库存参考实验](inventory_reference/库存参考实验.md)使用已保存的 PandaData 库存快照事后回溯，独立于正式冻结回放。

本目录是独立的豆油 Y／豆粕 M 实证。旧聊天中的研究与文件按原状冻结。当前目录包含研究所需的全部行情快照、配置、源码、交易账本和核验结果。

| 文件 | 内容 |
|---|---|
| [frozen_inputs.json](frozen_inputs.json) | 正式本地回放前记下的源码、协议和数据校验值 |
| [data/pandadata_calls.jsonl](data/pandadata_calls.jsonl) | PandaData 1.0.5 的真实接口调用参数、时间、结果与快照路径 |
| [results/local/run.json](results/local/run.json) | 正式本地运行记录、环境、结果和全部输出校验值 |
| [results/local/trades.csv](results/local/trades.csv) · [fills.csv](results/local/fills.csv) · [daily.csv](results/local/daily.csv) | 双腿手数、费用、成交与逐日盈亏 |
| [results/local/decision_changes.csv](results/local/decision_changes.csv) · [case_path.csv](results/local/case_path.csv) | 相对统计基线的开仓变化与关系失效复盘 |
| [local_replay_check.json](local_replay_check.json) | 在干净目录用冻结输入独立重跑的校验 |

## 本地复现

用 PowerShell 进入本目录。共享环境为 `quantworld` Python 3.12。回放读取目录内的快照，无需在线登录或重拉行情。正式回放会校验冻结文件，且保护已有的 `results/local`。复跑时把 `frozen_inputs.json` 及其列出的文件复制到干净目录，保持相对路径。

```powershell
$replay = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ('ym-replay-' + [guid]::NewGuid()))
$manifest = Get-Content -Raw -Encoding utf8 .\frozen_inputs.json | ConvertFrom-Json
foreach ($relative in $manifest.files.PSObject.Properties.Name) {
    $target = Join-Path $replay.FullName $relative
    [void][System.IO.Directory]::CreateDirectory((Split-Path -Parent $target))
    Copy-Item -LiteralPath $relative -Destination $target
}
Copy-Item -LiteralPath .\frozen_inputs.json -Destination $replay.FullName
& 'D:\Anaconda3\envs\quantworld\python.exe' -B -X utf8 -u (Join-Path $replay.FullName 'run_research.py') --mode local
```

留档环境的依赖版本见 [run.json](results/local/run.json)。冻结入口校验解释器路径，原环境为 `D:\Anaconda3\envs\quantworld\python.exe`。包内已有两份完整结果，可直接核验平台证据。

```powershell
& .\quantstudio_acceptance\compare.ps1
```

只有需要重新取数时才运行 `fetch_pandadata.py`。合约目录默认从旧项目的 PandaData 快照只读截取，实际使用的 90 个合约已存入 `data/contract_catalog.parquet`。重取的数据属于新的输入版本。

## 独立平台验收阶段

QuantStudio 已从实际工作台会话回放并通过验收。`--mode quantstudio` 使用同一冻结校验，并将输出留在 `results/quantstudio`。验收记录包含平台提交、会话日志、stdout、输出清单和逐项校验。 [QuantStudio 验收报告](quantstudio_acceptance/验收报告.md)

```powershell
& 'D:\Anaconda3\envs\quantworld\python.exe' -B -X utf8 -u .\run_research.py --mode quantstudio
```
