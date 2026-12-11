# 一键跑通演示（同一窗口内设置账号后执行 test + build）
# 用法：
#   cd 到「开发产物」目录后执行：
#   powershell -ExecutionPolicy Bypass -File .\跑通演示.ps1

$ErrorActionPreference = "Stop"

# 修复 Windows 终端中文乱码
try {
    chcp 65001 | Out-Null
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

# 请在运行前设置环境变量 PANDA_DATA_USERNAME 与 PANDA_DATA_PASSWORD
if (-not $env:PANDA_DATA_USERNAME) { throw "Please set environment variable PANDA_DATA_USERNAME" }
if (-not $env:PANDA_DATA_PASSWORD) { throw "Please set environment variable PANDA_DATA_PASSWORD" }

Set-Location -LiteralPath $PSScriptRoot

Write-Host ""
Write-Host "========== 1/2  python scripts/test.py ==========" -ForegroundColor Cyan
python scripts/test.py
if ($LASTEXITCODE -ne 0) { throw "test.py failed" }

Write-Host ""
Write-Host "========== 2/2  python scripts/build.py ==========" -ForegroundColor Cyan
python scripts/build.py
if ($LASTEXITCODE -ne 0) { throw "build.py failed" }

$parquet = Join-Path $PSScriptRoot "..\生产产物\数据库.parquet"
$parquet = [System.IO.Path]::GetFullPath($parquet)

Write-Host ""
Write-Host "DONE. Check parquet file:" -ForegroundColor Green
Write-Host $parquet
if (Test-Path -LiteralPath $parquet) {
    $item = Get-Item -LiteralPath $parquet
    Write-Host ("Size bytes: " + $item.Length)
    Write-Host ("LastWriteTime: " + $item.LastWriteTime)
} else {
    Write-Host "ERROR: parquet not found" -ForegroundColor Red
    exit 1
}
