# 一键跑通演示（test + build + validate）
# 本 skill 无外部数据源，无需账号即可跑通：
#     powershell -ExecutionPolicy Bypass -File .\跑通演示.ps1

$ErrorActionPreference = "Stop"

try {
    chcp 65001 | Out-Null
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

Set-Location -LiteralPath $PSScriptRoot

Write-Host ""
Write-Host "========== 1/5  python scripts/test.py ==========" -ForegroundColor Cyan
python scripts/test.py
if ($LASTEXITCODE -ne 0) { throw "test.py failed" }

Write-Host ""
Write-Host "========== 2/5  python scripts/build.py ==========" -ForegroundColor Cyan
python scripts/build.py
if ($LASTEXITCODE -ne 0) { throw "build.py failed" }

Write-Host ""
Write-Host "========== 3/5  python scripts/validate_build.py ==========" -ForegroundColor Cyan
python scripts/validate_build.py
if ($LASTEXITCODE -ne 0) { throw "validate_build.py failed" }

Write-Host ""
Write-Host "========== 4/5  python scripts/sensitivity.py (断点敏感性) ==========" -ForegroundColor Cyan
python scripts/sensitivity.py

Write-Host ""
Write-Host "========== 5/5  python scripts/run_record.py (EVO平台执行留痕) ==========" -ForegroundColor Cyan
python scripts/run_record.py

$parquet = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\生产产物\数据库.parquet"))
$html = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\生产产物\sample_dashboard.html"))
Write-Host ""
Write-Host "DONE." -ForegroundColor Green
Write-Host "parquet: $parquet"
Write-Host "html:    $html"
