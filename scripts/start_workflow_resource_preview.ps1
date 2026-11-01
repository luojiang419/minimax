param([int]$Port = 7866)
$ErrorActionPreference = 'Stop'
$PreviewRoot = Split-Path -Parent $PSScriptRoot
$PreviewPython = Join-Path $PreviewRoot 'runtime/python/python.exe'
if (-not (Test-Path -LiteralPath $PreviewPython)) { throw '请先通过工作台启动入口补齐本地 Python 运行时。' }
try {
    $Existing = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/node-info" -TimeoutSec 2
    if ($Existing.api -eq 'minimax-compute-node') { Write-Host "工作台已运行：http://127.0.0.1:$Port"; return }
} catch { }
Write-Host "收藏工作流工作台：http://127.0.0.1:$Port"
Push-Location $PreviewRoot
try { & $PreviewPython -s -X utf8 (Join-Path $PSScriptRoot 'workflow_resource_preview.py') --port $Port }
finally { Pop-Location }
