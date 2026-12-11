# 龙虎榜席位识别 + 策略回测 —— 一键跑通演示
# 用法：powershell -ExecutionPolicy Bypass -File .\跑通演示.ps1

$ErrorActionPreference = "Stop"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host " 龙虎榜席位性质识别 + 策略回测 演示" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# 1. 凭证（首次运行请替换为你的账号密码）
if (-not $env:PANDA_DATA_USERNAME) {
    Write-Host "未检测到账号密码，请先设置：" -ForegroundColor Yellow
    Write-Host '  $env:PANDA_DATA_USERNAME="你的账号"' -ForegroundColor Yellow
    Write-Host '  $env:PANDA_DATA_PASSWORD="你的密码"' -ForegroundColor Yellow
    Write-Host "然后重新运行本脚本" -ForegroundColor Yellow
    exit 1
}

# 2. 离线测试
Write-Host "`n[1/3] 离线测试..." -ForegroundColor Green
python scripts/test.py
if ($LASTEXITCODE -ne 0) {
    Write-Host "离线测试失败，终止" -ForegroundColor Red
    exit 1
}

# 3. 席位识别自检
Write-Host "`n[2/3] 席位识别自检..." -ForegroundColor Green
python scripts/seat_identify.py

# 4. 生产（默认最近一个月）
Write-Host "`n[3/3] 生产运行（拉数+识别+回测）..." -ForegroundColor Green
$start = (Get-Date).AddMonths(-1).ToString("yyyyMMdd")
$end = (Get-Date).ToString("yyyyMMdd")
python scripts/run_production.py --start $start --end $end

Write-Host "`n完成！产物在 ..\生产产物\ 目录" -ForegroundColor Green
