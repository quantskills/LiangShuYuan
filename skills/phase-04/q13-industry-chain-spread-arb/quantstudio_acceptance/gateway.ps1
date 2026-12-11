param([Parameter(Mandatory)][ValidateSet('Submit','Poll','Probe','Native')][string]$Action)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$base = 'http://127.0.0.1:3097'
$statePath = Join-Path $PSScriptRoot 'submission.json'

function Invoke-Platform([string]$Endpoint, [hashtable]$Arguments) {
    $id = [guid]::NewGuid().ToString()
    $request = @{type='client-request'; rpcId=$id; method=$Endpoint; payload=@{args=$Arguments}}
    $json = ConvertTo-Json -InputObject $request -Depth 30 -Compress
    $response = Invoke-RestMethod -Uri "$base/api/$Endpoint" -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($json)) -TimeoutSec 150
    if ($response.rpcId -ne $id -or $response.type -ne 'server-response') { throw "Unexpected response for $Endpoint" }
    if (-not $response.result.ok) { throw "$Endpoint failed [$($response.result.error.code)]: $($response.result.error.message)" }
    return $response.result.value
}

if ($Action -eq 'Probe') {
    $state = Get-Content -Raw -Encoding utf8 -LiteralPath $statePath | ConvertFrom-Json
    $catalog = Invoke-Platform 'session/modelCatalog' @{}
    $commands = Invoke-Platform 'commands/list' @{agentId=$state.session.sessionId}
    [pscustomobject]@{catalog=$catalog; commands=@($commands | Select-Object name,description)} | ConvertTo-Json -Depth 7
    return
}

if ($Action -eq 'Submit') {
    if ((Test-Path -LiteralPath $statePath) -or (Test-Path -LiteralPath (Join-Path $project 'results/quantstudio'))) {
        throw 'An acceptance submission or output already exists'
    }
    $command = "& 'D:\Anaconda3\envs\quantworld\python.exe' -B -X utf8 -u .\run_research.py --mode quantstudio"
    $prompt = @"
这是 QuantStudio 本地平台验收。用户已授权在当前项目工作区运行一次冻结回放。请用平台的 PowerShell 执行工具在当前工作目录实际执行下面这一条命令，等待进程退出，再报告退出码及程序 stdout 中的 YM_RESEARCH_COMPLETE 和 JSON 行。请保持冻结代码、数据及原 results/local，使用程序自己的 results/quantstudio 输出。本任务仅需本地执行，直接使用现有工作区，无需取数、上传、提交、委托、其他命令或创建额外文件。请勿用文字模拟工具执行。

$command
"@
    $create = @{cwd=$project}
    $session = Invoke-Platform 'session/create' @{request=$create}
    $promptRequest = @{sessionId=$session.sessionId; requestId=[guid]::NewGuid().ToString(); mode='queue'; content=@(@{type='text';text=$prompt}); clientTimeZone='Asia/Shanghai'}
    $saved = [ordered]@{platform='QuantStudio'; entry="$base/api/session/prompt"; create=$create; session=$session; prompt_request=$promptRequest; command=$command; requested_at=[DateTimeOffset]::Now.ToString('o'); frozen_manifest_sha256=(Get-FileHash -Algorithm SHA256 (Join-Path $project 'frozen_inputs.json')).Hash.ToLowerInvariant()}
    $saved | ConvertTo-Json -Depth 14 | Set-Content -LiteralPath $statePath -Encoding utf8
    $saved.ack = Invoke-Platform 'session/prompt' @{request=$promptRequest}
    $saved | ConvertTo-Json -Depth 14 | Set-Content -LiteralPath $statePath -Encoding utf8
    [pscustomobject]@{sessionId=$session.sessionId; accepted=$saved.ack.accepted} | ConvertTo-Json
    return
}

$state = Get-Content -Raw -Encoding utf8 -LiteralPath $statePath | ConvertFrom-Json
if ($Action -eq 'Native') {
    $priorPath = Join-Path $PSScriptRoot 'session_log.json'
    $prior = Get-Content -Raw -Encoding utf8 -LiteralPath $priorPath | ConvertFrom-Json
    $last = @($prior.records.event | Where-Object type -eq 'turn/end')[-1]
    if ($last.data.reason.error.code -ne 'MISSING_CREDENTIAL' -or (Test-Path -LiteralPath (Join-Path $project 'results/quantstudio')) -or $state.native) {
        throw 'Native dispatch requires the failed default-model turn and no existing output'
    }
    Copy-Item -LiteralPath $priorPath -Destination (Join-Path $PSScriptRoot 'default_route_failure.json')
    $argsNative = @{agentId=$state.session.sessionId;line='/ym-frozen-acceptance';images=@()}
    $commands = Invoke-Platform 'commands/list' @{agentId=$state.session.sessionId}
    if ('ym-frozen-acceptance' -notin $commands.name) { throw 'The QuantStudio local command is not mounted' }
    $native = [ordered]@{entry="$base/api/commands/execute";args=$argsNative;requested_at=[DateTimeOffset]::Now.ToString('o')}
    $state | Add-Member -NotePropertyName native -NotePropertyValue $native
    $state | ConvertTo-Json -Depth 18 | Set-Content -LiteralPath $statePath -Encoding utf8
    $native.response = Invoke-Platform 'commands/execute' $argsNative
    $state | ConvertTo-Json -Depth 18 | Set-Content -LiteralPath $statePath -Encoding utf8
    $native.response | ConvertTo-Json -Depth 14
    return
}
$request = @{address=@{kind='session';sessionId=$state.session.sessionId};throughSeq=2147483647;maxMessages=100}
try { $page = Invoke-Platform 'session/page' @{request=$request} }
catch {
    if ($_.Exception.Message -notmatch 'past cursor (\d+)') { throw }
    $request.throughSeq = [int]$Matches[1]
    $page = Invoke-Platform 'session/page' @{request=$request}
}
$page | ConvertTo-Json -Depth 90 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'session_log.json') -Encoding utf8
$page.PSObject.Properties | ForEach-Object { [pscustomobject]@{key=$_.Name;count=@($_.Value).Count} } | ConvertTo-Json
$events = $page.records
if (-not $events) { $events = $page.items }
if ($events) { $events | Select-Object -Last 12 | ForEach-Object { $_.event | Select-Object type,seq } | ConvertTo-Json }
