$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function Get-Digest([string]$Path) {
    (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}
function Read-Json([string]$Path) {
    Get-Content -Encoding utf8 -Raw -LiteralPath $Path | ConvertFrom-Json
}

$manifest = Join-Path $root 'frozen_inputs.json'
$inputHash = Get-Digest $manifest
$submission = Read-Json (Join-Path $PSScriptRoot 'submission.json')
$platformLog = Join-Path $PSScriptRoot 'session_log.json'
if (-not $submission.ack.accepted -or -not (Test-Path -LiteralPath $platformLog)) { throw 'Platform submission evidence is required' }
$log = Read-Json $platformLog
$native = $submission.native.response
$event = @($log.records.event | Where-Object { $_.type -eq 'command/done' -and $_.data.commandId -eq $native.commandId })
if ($event.Count -ne 1 -or $event[0].data.kind -ne 'success' -or $native.result.kind -ne 'success') { throw 'Platform command success is missing' }
$toolLine = ($event[0].data.text -split "`n" | Where-Object { $_.StartsWith('Platform pwsh result: ') })
if (@($toolLine).Count -ne 1) { throw 'Platform execution result is missing' }
$tool = $toolLine.Substring('Platform pwsh result: '.Length) | ConvertFrom-Json
if ($tool.isError -or $tool.value.exitCode -ne 0 -or $tool.value.stdout.text -notmatch 'YM_RESEARCH_COMPLETE quantstudio') { throw 'Platform execution did not complete' }
$tool.value.stdout.text | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'stdout.log') -Encoding utf8 -NoNewline
$tool.value.stderr.text | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'stderr.log') -Encoding utf8 -NoNewline
foreach ($file in (Read-Json $manifest).files.PSObject.Properties) {
    if ((Get-Digest (Join-Path $root $file.Name)) -cne $file.Value) { throw "Frozen file mismatch: $($file.Name)" }
}

$localPath = Join-Path $root 'results/local'
$platformPath = Join-Path $root 'results/quantstudio'
$local = Read-Json (Join-Path $localPath 'run.json')
$platform = Read-Json (Join-Path $platformPath 'run.json')
if ($platform.mode -ne 'quantstudio' -or $local.mode -ne 'local' -or
    $platform.input_manifest_sha256 -ne $inputHash -or $local.input_manifest_sha256 -ne $inputHash -or
    $submission.frozen_manifest_sha256 -ne $inputHash) { throw 'Run identity or frozen manifest mismatch' }

$names = @($local.outputs.PSObject.Properties.Name; $platform.outputs.PSObject.Properties.Name;
           Get-ChildItem -LiteralPath $localPath,$platformPath -File | Where-Object Name -ne 'run.json' | Select-Object -ExpandProperty Name) | Sort-Object -Unique
$rows = foreach ($name in $names) {
    $l = Join-Path $localPath $name
    $p = Join-Path $platformPath $name
    $left = if (Test-Path -LiteralPath $l -PathType Leaf) { Get-Digest $l }
    $right = if (Test-Path -LiteralPath $p -PathType Leaf) { Get-Digest $p }
    [pscustomobject]@{file=$name; local_sha256=$left; quantstudio_sha256=$right;
        local_manifest_match=($left -and $left -ceq $local.outputs.$name);
        quantstudio_manifest_match=($right -and $right -ceq $platform.outputs.$name);
        byte_identical=([bool]$left -and $left -ceq $right)}
}
$rows | Export-Csv -NoTypeInformation -Encoding utf8 -LiteralPath (Join-Path $PSScriptRoot 'output_comparison.csv')
$bad = @($rows | Where-Object { -not ($_.local_manifest_match -and $_.quantstudio_manifest_match -and $_.byte_identical) })
$metadata = foreach ($name in @('study','interpreter','versions','holdout','audit','input_manifest_sha256')) {
    $a = ConvertTo-Json -InputObject $local.$name -Depth 25 -Compress
    $b = ConvertTo-Json -InputObject $platform.$name -Depth 25 -Compress
    [pscustomobject]@{field=$name; match=($a -ceq $b)}
}
$metadataBad = @($metadata | Where-Object { -not $_.match })
$summary = [ordered]@{passed=($bad.Count -eq 0 -and $metadataBad.Count -eq 0); session_id=$submission.session.sessionId;
    command_id=$native.commandId; exit_code=$tool.value.exitCode;
    frozen_input_files=@((Read-Json $manifest).files.PSObject.Properties).Count; manifest_sha256=$inputHash;
    session_log_sha256=(Get-Digest $platformLog); output_count=@($rows).Count; output_matches=@($rows).Count-$bad.Count;
    run_json_fields=$metadata; platform_started_at=$platform.started_at; platform_completed_at=$platform.completed_at;
    compared_at=[DateTimeOffset]::Now.ToString('o')}
$summary | ConvertTo-Json -Depth 15 | Set-Content -Encoding utf8 -LiteralPath (Join-Path $PSScriptRoot 'verification.json')
$summary | ConvertTo-Json -Depth 15
if (-not $summary.passed) { exit 1 }
