$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $projectRoot
Write-Host "正在启动综区规划可视化服务..."
Write-Host "浏览器访问：http://127.0.0.1:8765/"
python -m backend.main --host 127.0.0.1 --port 8765
