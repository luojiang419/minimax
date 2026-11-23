param([int]$Port = 7890)

$ErrorActionPreference = 'Stop'
if ($Port -lt 1 -or $Port -gt 65535) { throw '端口须为 1–65535' }
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$candidates = @(
    (Join-Path $projectRoot 'runtime/python/python.exe'),
    (Join-Path $projectRoot '.venv/Scripts/python.exe')
)
$nodePython = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $nodePython) { throw '未找到运行时 Python，请先安装完整节点运行环境' }
$env:MINIMAX_WEB_HOST = '0.0.0.0'
$env:MINIMAX_WEB_PORT = [string]$Port
Set-Location -LiteralPath $projectRoot
& (Join-Path $projectRoot 'scripts\configure_hardware.ps1') -Root $projectRoot | Out-Null
Write-Host "MiniMax 算力节点：http://<本机局域网 IP>:$Port"
& $nodePython -m app.server
