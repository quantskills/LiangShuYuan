# 一键跑通：test → build → validate
# 先设置：
#   $env:PANDA_DATA_USERNAME="..."
#   $env:PANDA_DATA_PASSWORD="..."

$ErrorActionPreference = "Stop"
try {
    chcp 65001 | Out-Null
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

if (-not $env:PANDA_DATA_USERNAME -or -not $env:PANDA_DATA_PASSWORD) {
    throw "Set PANDA_DATA_USERNAME / PANDA_DATA_PASSWORD first (do not hardcode secrets)"
}
Set-Location -LiteralPath $PSScriptRoot

Write-Host "========== 1/3 test.py ==========" -ForegroundColor Cyan
python scripts/test.py
if ($LASTEXITCODE -ne 0) { throw "test failed" }

Write-Host "========== 2/3 build.py ==========" -ForegroundColor Cyan
python scripts/build.py --start 20250101 --end 20250630
if ($LASTEXITCODE -ne 0) { throw "build failed" }

Write-Host "========== 3/3 validate_build.py ==========" -ForegroundColor Cyan
python scripts/validate_build.py
if ($LASTEXITCODE -ne 0) { throw "validate failed" }

Write-Host "DONE. Open ..\生产产物\sample_dashboard.html" -ForegroundColor Green
