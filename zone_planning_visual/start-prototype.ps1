param(
    [int]$Port = 8765
)

$prototypePath = Join-Path $PSScriptRoot "prototype"
$url = "http://127.0.0.1:$Port/"

Write-Host "综区规划高保真原型：$url"
Write-Host "按 Ctrl+C 停止本地服务。"
Start-Process $url
python -m http.server $Port --bind 127.0.0.1 --directory $prototypePath

